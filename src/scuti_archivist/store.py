"""SQLite storage for Archivist: collections, documents, chunks, FTS5 and vectors.

Every method here is synchronous and blocking by design; callers wrap it in
``asyncio.to_thread``. Each call opens its own connection and closes it; writes
run under ``BEGIN IMMEDIATE`` inside a transaction, so a failed write rolls
back and leaves the old data. Deleting a collection or document cascades to its
chunks, and the FTS5 triggers keep the full-text index in step.
"""

from __future__ import annotations

import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path

import numpy as np

from .errors import Conflict, LimitExceeded, ModelChanged, NotFound

_SCHEMA = """
CREATE TABLE IF NOT EXISTS collections (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    owner TEXT NOT NULL,
    shared INTEGER NOT NULL DEFAULT 0,
    embed_model TEXT,
    embed_dim INTEGER,
    created REAL NOT NULL,
    UNIQUE(owner, name)
);
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    chunks INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS documents_by_collection ON documents(collection_id);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    page INTEGER,
    text TEXT NOT NULL,
    vector BLOB
);
CREATE INDEX IF NOT EXISTS chunks_by_document ON chunks(document_id);
CREATE INDEX IF NOT EXISTS chunks_by_collection ON chunks(collection_id);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, content='chunks', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_au AFTER UPDATE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
    INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
"""


def _new_id() -> str:
    return uuid.uuid4().hex


def _pack_vector(vector: np.ndarray) -> bytes:
    return np.asarray(vector, dtype="<f4").tobytes()


class Store:
    """The SQLite file behind one :class:`~scuti_archivist.core.Archivist`."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    # ---- connections -------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=30000")
        return db

    def initialize(self) -> None:
        """Create the schema (WAL mode). Safe to call again."""
        with closing(self._connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            with db:
                db.executescript(_SCHEMA)

    # ---- collections -------------------------------------------------------

    def insert_collection(self, *, owner: str, name: str, shared: bool) -> sqlite3.Row:
        """Add a collection; sqlite3.IntegrityError when the owner already has that name."""
        collection_id = _new_id()
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT INTO collections(id, name, owner, shared, created) VALUES(?,?,?,?,?)",
                (collection_id, name, owner, 1 if shared else 0, time.time()),
            )
            return db.execute(
                "SELECT * FROM collections WHERE id=?", (collection_id,)
            ).fetchone()

    def list_collections(self, owner: str) -> list[sqlite3.Row]:
        """The owner's collections plus shared ones; empty owner (operator) sees all."""
        with closing(self._connect()) as db:
            if not owner:
                return db.execute(
                    "SELECT * FROM collections ORDER BY created, id"
                ).fetchall()
            return db.execute(
                "SELECT * FROM collections WHERE owner=? OR shared=1 ORDER BY created, id",
                (owner,),
            ).fetchall()

    def get_collection(self, collection_id: str) -> sqlite3.Row | None:
        with closing(self._connect()) as db:
            return db.execute(
                "SELECT * FROM collections WHERE id=?", (collection_id,)
            ).fetchone()

    def update_collection_shared(self, collection_id: str, shared: bool) -> sqlite3.Row | None:
        with closing(self._connect()) as db, db:
            db.execute(
                "UPDATE collections SET shared=? WHERE id=?",
                (1 if shared else 0, collection_id),
            )
            return db.execute(
                "SELECT * FROM collections WHERE id=?", (collection_id,)
            ).fetchone()

    def delete_collection(self, collection_id: str) -> None:
        """Remove the collection; its documents and chunks cascade away."""
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM collections WHERE id=?", (collection_id,))

    # ---- documents ---------------------------------------------------------

    def insert_document(
        self, *, collection_id: str, title: str, source: str, chunks: list[dict],
        max_chunks: int, embedding: tuple[str, int] | None
    ) -> sqlite3.Row:
        """Insert a document and its chunks in one transaction.

        Each chunk dict needs ``text`` and ``page`` and may carry ``vector``.
        Any failure rolls the whole write back.
        """
        document_id = _new_id()
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT embed_model, embed_dim FROM collections WHERE id=?", (collection_id,)
            ).fetchone()
            if row is None:
                raise NotFound("That collection does not exist.")
            count = db.execute("SELECT COUNT(*) FROM chunks WHERE collection_id=?", (collection_id,)).fetchone()[0]
            if count + len(chunks) > max_chunks:
                raise LimitExceeded(f"The collection would exceed {max_chunks} chunks.")
            if embedding is not None:
                if row["embed_model"] is None:
                    db.execute("UPDATE collections SET embed_model=?, embed_dim=? WHERE id=?", (*embedding, collection_id))
                elif tuple(row) != embedding:
                    raise ModelChanged("This collection uses a different embedding model or dimension; reindex it first.")
            db.execute(
                "INSERT INTO documents(id, collection_id, title, source, chunks, created) "
                "VALUES(?,?,?,?,?,?)",
                (document_id, collection_id, title, source, len(chunks), time.time()),
            )
            _insert_chunks(db, document_id, collection_id, chunks)
            return db.execute(
                "SELECT * FROM documents WHERE id=?", (document_id,)
            ).fetchone()

    def get_document(self, document_id: str) -> sqlite3.Row | None:
        with closing(self._connect()) as db:
            return db.execute(
                "SELECT * FROM documents WHERE id=?", (document_id,)
            ).fetchone()

    def list_documents(self, collection_id: str) -> list[sqlite3.Row]:
        with closing(self._connect()) as db:
            return db.execute(
                "SELECT * FROM documents WHERE collection_id=? ORDER BY created, id",
                (collection_id,),
            ).fetchall()

    def delete_document(self, document_id: str) -> None:
        """Remove the document; its chunks (and their FTS5 rows) cascade away."""
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM documents WHERE id=?", (document_id,))

    # ---- chunks ------------------------------------------------------------

    def collection_chunks(self, collection_id: str) -> list[sqlite3.Row]:
        """The (id, text) rows of every chunk in a collection."""
        with closing(self._connect()) as db:
            return db.execute(
                "SELECT id, text FROM chunks WHERE collection_id=? ORDER BY id", (collection_id,)
            ).fetchall()

    def replace_vectors(
        self, collection_id: str, chunk_ids: list[int], vectors: list[np.ndarray],
        model: str | None, dim: int | None,
    ) -> None:
        """Swap in every vector and the model in one transaction.

        Conflict when the chunks changed since they were read, so no chunk keeps a
        vector of the old model.
        """
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute(
                "SELECT id FROM chunks WHERE collection_id=? ORDER BY id", (collection_id,)
            ).fetchall()
            if [row["id"] for row in current] != chunk_ids:
                raise Conflict("The collection changed during reindexing. Run reindex again.")
            db.executemany(
                "UPDATE chunks SET vector=? WHERE id=?",
                [(_pack_vector(vector), chunk_id) for chunk_id, vector in zip(chunk_ids, vectors)],
            )
            db.execute(
                "UPDATE collections SET embed_model=?, embed_dim=? WHERE id=?",
                (model, dim, collection_id),
            )

    def collection_chunk_count(self, collection_id: str) -> int:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT COUNT(*) AS n FROM chunks WHERE collection_id=?", (collection_id,)
            ).fetchone()
        return int(row["n"])

    def total_counts(self) -> dict:
        with closing(self._connect()) as db:
            collections = db.execute(
                "SELECT COUNT(*) AS n FROM collections"
            ).fetchone()["n"]
            documents = db.execute("SELECT COUNT(*) AS n FROM documents").fetchone()["n"]
            chunks = db.execute("SELECT COUNT(*) AS n FROM chunks").fetchone()["n"]
        return {"collections": collections, "documents": documents, "chunks": chunks}

    def collection_counts(self) -> list[sqlite3.Row]:
        """(collection_id, documents, chunks) for every collection with documents."""
        with closing(self._connect()) as db:
            return db.execute(
                "SELECT c.id AS collection_id, "
                "(SELECT COUNT(*) FROM documents d WHERE d.collection_id = c.id) AS documents, "
                "(SELECT COUNT(*) FROM chunks k WHERE k.collection_id = c.id) AS chunks "
                "FROM collections c "
                "WHERE EXISTS (SELECT 1 FROM documents d WHERE d.collection_id = c.id)"
            ).fetchall()

    def vectorable_collections(self) -> dict:
        """Collections with a recorded embedding model, as {id: (model, dim)}."""
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT id, embed_model, embed_dim FROM collections "
                "WHERE embed_model IS NOT NULL AND embed_model != '' AND embed_dim IS NOT NULL"
            ).fetchall()
        return {row["id"]: (row["embed_model"], int(row["embed_dim"])) for row in rows}

    # ---- search ------------------------------------------------------------

    def bm25_candidates(
        self, match: str, collection_ids: list[str], limit: int
    ) -> list[sqlite3.Row]:
        """The ``limit`` best FTS5 rows over the given collections.

        ``match`` is a raw FTS5 MATCH expression; the caller quotes every token
        (``core._fts_match``). ``bm25`` scores ascending, best first.
        """
        if not collection_ids:
            return []
        placeholders = ",".join("?" for _ in collection_ids)
        with closing(self._connect()) as db:
            return db.execute(
                "SELECT c.id AS chunk_id, c.document_id, c.collection_id, col.name AS "
                "collection_name, doc.title AS title, c.page, c.text "
                f"FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid "
                "JOIN collections col ON col.id = c.collection_id "
                "JOIN documents doc ON doc.id = c.document_id "
                f"WHERE chunks_fts MATCH ? AND c.collection_id IN ({placeholders}) "
                "ORDER BY bm25(chunks_fts) LIMIT ?",
                (match, *collection_ids, limit),
            ).fetchall()

    def vector_candidates(
        self, collection_ids: list[str], model: str, query: np.ndarray, limit: int
    ) -> list[sqlite3.Row]:
        """Rank compatible vectors by cosine before returning the bounded result set."""
        if not collection_ids:
            return []

        def cosine(blob: bytes) -> float | None:
            vector = np.frombuffer(blob, dtype="<f4").astype(np.float64)
            if vector.size != query.size or not np.isfinite(vector).all():
                return None
            norm = np.linalg.norm(vector)
            return float((vector @ query) / norm) if norm else 0.0

        placeholders = ",".join("?" for _ in collection_ids)
        with closing(self._connect()) as db:
            db.create_function("archivist_cosine", 1, cosine, deterministic=True)
            return db.execute(
                "SELECT c.id AS chunk_id, c.document_id, c.collection_id, col.name AS "
                "collection_name, doc.title AS title, c.page, c.text, archivist_cosine(c.vector) AS similarity "
                "FROM chunks c JOIN collections col ON col.id = c.collection_id "
                "JOIN documents doc ON doc.id = c.document_id "
                f"WHERE c.collection_id IN ({placeholders}) AND col.embed_model = ? "
                "AND col.embed_dim = ? AND length(c.vector) = ? "
                "ORDER BY similarity DESC NULLS LAST, c.id LIMIT ?",
                (*collection_ids, model, query.size, query.size * 4, limit),
            ).fetchall()


def _insert_chunks(
    db: sqlite3.Connection, document_id: str, collection_id: str, chunks: list[dict]
) -> None:
    db.executemany(
        "INSERT INTO chunks(document_id, collection_id, seq, page, text, vector) "
        "VALUES(?,?,?,?,?,?)",
        [
            (
                document_id,
                collection_id,
                seq,
                chunk.get("page"),
                chunk["text"],
                _pack_vector(chunk["vector"]) if chunk.get("vector") is not None else None,
            )
            for seq, chunk in enumerate(chunks)
        ],
    )
