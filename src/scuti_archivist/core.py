"""The Archivist facade: collections, documents and search over them.

Everything public is async. Blocking work (SQLite, numpy, model calls) runs
through ``asyncio.to_thread`` or inside the connectors, so nothing blocks the
event loop. All writes are transactional: a failed add or reindex leaves the
old data in place. An ``owner`` of ``None`` is the operator, who sees and
manages everything.
"""

from __future__ import annotations

import asyncio
import re
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Sequence

import numpy as np

from . import chunking
from .connectors import (
    BuiltinReranker,
    Embedder,
    HarrierEmbedder,
    Reranker,
    load_torch_before_paddle,
)
from .documents import extract
from .errors import (
    ArchivistError,
    Conflict,
    EngineFailed,
    FileRejected,
    LimitExceeded,
    ModelChanged,
    NotFound,
    PermissionDenied,
)
from .models import (
    Collection,
    Document,
    Embedding,
    Hit,
    SearchResult,
    Segment,
)
from .store import Store

DEFAULT = object()  # sentinel: build the default connector for this part

_MAX_NAME = 80
_MAX_TITLE = 200
_MAX_QUERY = 4000
_MAX_TOP_K = 50
_BATCH = 64

_BM25_CANDIDATES = 30
_VECTOR_CANDIDATES = 30
_RERANK_POOL = 30
_RRF_K = 60

_TOKEN = re.compile(r"[^\W]+", re.UNICODE)  # letters, digits, underscore


def _fts_match(query: str) -> str:
    """Quote every word of the query and join with OR; "" when there are no words.

    The raw query text never reaches FTS5 syntax: each token becomes a quoted
    string, so operators and punctuation in user input are inert. A match of
    only punctuation would raise, hence the empty-string guard at the caller.
    """
    tokens = _TOKEN.findall(query)
    return " OR ".join(f'"{token.replace(chr(34), chr(34) * 2)}"' for token in tokens)


class Archivist:
    """Search-only RAG store: collections of documents, chunked and embedded.

    Defaults: the built-in Harrier embedder, the built-in Qwen3 reranker and a
    Lens for document reading, all under ``models_dir``. ``reranker=None`` turns
    reranking off; ``lens=None`` turns OCR off. Model libraries are optional extras; the built-ins are imported
    inside :meth:`__init__` and only when asked for.
    """

    def __init__(
        self,
        path: str | Path,
        *,
        embedder: Embedder | None = None,
        reranker: Reranker | None | object = DEFAULT,
        lens=DEFAULT,
        models_dir: str | Path = "models",
        max_file_bytes: int = 20 * 1024 * 1024,
        max_document_chars: int = 2_000_000,
        max_chunks: int = 100_000,
    ) -> None:
        models_path = Path(models_dir)
        self._store = Store(path)
        self._embedder = (
            embedder if embedder is not None else HarrierEmbedder(models_path / "harrier")
        )
        self._reranker: Reranker | None = (
            BuiltinReranker(models_path / "qwen3-reranker") if reranker is DEFAULT else reranker
        )
        if lens is DEFAULT:
            from scuti_lens import Lens  # optional extra; only here when reading files

            self._lens = Lens(
                models_dir=str(models_path / "paddle"),
                max_pages=500,
                max_bytes=max_file_bytes,
                max_result_chars=max_document_chars,
                timeout_s=600,
            )
        else:
            self._lens = lens
        self._max_file_bytes = max_file_bytes
        self._max_document_chars = max_document_chars
        self._max_chunks = max_chunks
        self._ready = False

    # ---- lifecycle ---------------------------------------------------------

    async def _ensure_ready(self) -> None:
        if not self._ready:
            if self._lens is not None:  # OCR may load PaddlePaddle later
                await asyncio.to_thread(load_torch_before_paddle)
            await asyncio.to_thread(self._store.initialize)
            self._ready = True

    async def download(self) -> None:
        """Download every built-in part that has weights (embedder, reranker, OCR lens).

        Fails with :class:`EngineFailed` naming the parts that failed; parts
        with nothing to pull (an injected connector, or off) are skipped.
        """
        await self._ensure_ready()
        failures: list[str] = []
        for label, part in (
            ("embedding", self._embedder),
            ("reranker", self._reranker),
            ("OCR", self._lens),
        ):
            downloader = getattr(part, "download", None) if part is not None else None
            if downloader is None:
                continue
            try:
                await downloader()
            except ArchivistError as error:
                failures.append(str(error))
            except Exception:
                failures.append(f"The {label} model could not be downloaded.")
        if failures:
            raise EngineFailed("; ".join(failures))

    async def close(self) -> None:
        """Close the embedder, the reranker and the lens. The store needs nothing."""
        for part in (self._embedder, self._reranker, self._lens):
            closer = getattr(part, "close", None) if part is not None else None
            if closer is not None:
                try:
                    await closer()
                except Exception:
                    pass

    # ---- collections -------------------------------------------------------

    async def create_collection(
        self, owner: str | None, name: str, *, shared: bool = False
    ) -> Collection:
        await self._ensure_ready()
        checked = _check_name(name)
        owner_key = _owner_key(owner)
        try:
            row = await asyncio.to_thread(
                self._store.insert_collection,
                owner=owner_key,
                name=checked,
                shared=shared,
            )
        except sqlite3.IntegrityError as error:
            raise Conflict("A collection with that name already exists.") from error
        return _collection_from_row(row, documents=0, chunks=0)

    async def list_collections(self, owner: str | None) -> list[Collection]:
        """The caller's own collections plus every shared one."""
        await self._ensure_ready()
        rows, counts = await asyncio.gather(
            asyncio.to_thread(self._store.list_collections, _owner_key(owner)),
            self._collection_counts(),
        )
        return [
            _collection_from_row(row, documents=counts.get(row["id"], (0, 0))[0],
                                 chunks=counts.get(row["id"], (0, 0))[1])
            for row in rows
        ]

    async def update_collection(
        self, owner: str | None, collection_id: str, *, shared: bool
    ) -> Collection:
        await self._ensure_ready()
        owner_key = _owner_key(owner)
        row = await self._readable_collection(owner_key, collection_id)
        if owner_key and row["owner"] != owner_key:
            raise PermissionDenied("Only the owner can change a collection.")
        updated = await asyncio.to_thread(
            self._store.update_collection_shared, collection_id, shared
        )
        documents, chunks = await asyncio.to_thread(
            self._one_collection_count_sync, collection_id
        )
        return _collection_from_row(updated, documents=documents, chunks=chunks)

    async def delete_collection(self, owner: str | None, collection_id: str) -> None:
        await self._ensure_ready()
        owner_key = _owner_key(owner)
        row = await self._readable_collection(owner_key, collection_id)
        if owner_key and row["owner"] != owner_key:
            raise PermissionDenied("Only the owner can delete a collection.")
        await asyncio.to_thread(self._store.delete_collection, collection_id)

    # ---- documents ---------------------------------------------------------

    async def add_file(
        self, owner: str | None, collection_id: str, filename: str, data: bytes
    ) -> Document:
        """Read *filename* through the Lens and add its text to the collection.

        ``Document.source`` is the file name only, never a path. Size limits
        are checked before any model runs.
        """
        await self._ensure_ready()
        owner_key = _owner_key(owner)
        collection = await self._writable_collection(owner_key, collection_id)
        if not isinstance(filename, str) or not Path(filename).name:
            raise FileRejected("A file name is needed.")
        source = Path(filename.replace("\\", "/")).name
        if not isinstance(data, (bytes, bytearray)) or not data:
            raise FileRejected("The file is empty.")
        if len(data) > self._max_file_bytes:
            raise LimitExceeded("The file is too large.")
        segments = await self._extract(source, bytes(data))
        return await self._add_segments(collection, segments, title=source, source=source)

    async def add_text(
        self, owner: str | None, collection_id: str, title: str, text: str
    ) -> Document:
        """Add a plain-text document to the collection."""
        await self._ensure_ready()
        owner_key = _owner_key(owner)
        collection = await self._writable_collection(owner_key, collection_id)
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= _MAX_TITLE:
            raise FileRejected(f"The title needs 1 to {_MAX_TITLE} characters.")
        if not isinstance(text, str) or not text.strip():
            raise FileRejected("The text is empty.")
        if len(text) > self._max_document_chars:
            raise LimitExceeded("The document is too large.")
        segments = [Segment(text=text, page=None)]
        return await self._add_segments(collection, segments, title=title.strip(), source="")

    async def list_documents(self, owner: str | None, collection_id: str) -> list[Document]:
        await self._ensure_ready()
        owner_key = _owner_key(owner)
        await self._readable_collection(owner_key, collection_id)
        rows = await asyncio.to_thread(self._store.list_documents, collection_id)
        return [_document_from_row(row) for row in rows]

    async def delete_document(self, owner: str | None, document_id: str) -> None:
        await self._ensure_ready()
        owner_key = _owner_key(owner)
        document = await asyncio.to_thread(self._store.get_document, document_id)
        if document is None:
            raise NotFound("That document does not exist.")
        collection = await self._readable_collection(owner_key, document["collection_id"])
        if owner_key and collection["owner"] != owner_key:
            raise PermissionDenied("Only the owner can delete a document.")
        await asyncio.to_thread(self._store.delete_document, document_id)

    # ---- search ------------------------------------------------------------

    async def search(
        self,
        owner: str | None,
        query: str,
        *,
        collection_id: str | None = None,
        top_k: int = 5,
    ) -> SearchResult:
        """Search readable collections: BM25 and vector legs merged by RRF, then reranked.

        Collections built with another embedding model are searched by keyword
        only and named in ``warnings``. An embedder or reranker that fails
        degrades the search with a warning instead of failing the call.
        """
        await self._ensure_ready()
        if not isinstance(query, str) or not query.strip():
            raise FileRejected("The query is empty.")
        if len(query) > _MAX_QUERY:
            raise FileRejected(f"The query is longer than {_MAX_QUERY} characters.")
        if not isinstance(top_k, int) or isinstance(top_k, bool) or not 1 <= top_k <= _MAX_TOP_K:
            raise FileRejected(f"top_k must be 1 to {_MAX_TOP_K}.")
        owner_key = _owner_key(owner)
        if collection_id is not None:
            collection = await self._readable_collection(owner_key, collection_id)
            readable_ids = [collection["id"]]
        else:
            readable_ids = [
                row["id"]
                for row in await asyncio.to_thread(self._store.list_collections, owner_key)
            ]
        if not readable_ids:
            return SearchResult(hits=(), reranked=False)

        warnings: list[str] = []
        vectorable = await asyncio.to_thread(self._store.vectorable_collections)

        # Keyword leg: the 30 best by BM25 over every readable collection.
        keyword_rows: list = []
        match = _fts_match(query)
        if match:
            keyword_rows = await asyncio.to_thread(
                self._store.bm25_candidates, match, readable_ids, max(top_k, _BM25_CANDIDATES)
            )

        # Vector leg: only collections whose recorded model matches this embedder.
        vector_rows: list = []
        query_vector: np.ndarray | None = None
        if any(cid in vectorable for cid in readable_ids):
            try:
                embedding = await self._embedder.embed([query], query=True)
                vectors = _embedding_vectors(embedding, 1)
                query_vector = _l2_normalize(vectors[0])
            except Exception:
                warnings.append("Embedding the query failed; searched by keyword only.")
            else:
                expected = (embedding.model, len(query_vector))
                usable = [cid for cid in readable_ids if vectorable.get(cid) == expected]
                if any(cid in vectorable and vectorable[cid] != expected for cid in readable_ids):
                    warnings.append(
                        "Searched by keyword only in collections whose embedding model or "
                        "dimension differs; reindex them to search by meaning."
                    )
                vector_rows = await asyncio.to_thread(
                    self._store.vector_candidates, usable, embedding.model, query_vector,
                    max(top_k, _VECTOR_CANDIDATES),
                )

        fused = _fuse(keyword_rows, vector_rows)
        if not fused:
            return SearchResult(hits=(), reranked=False, warnings=tuple(warnings))

        pool = fused[:max(top_k, _RERANK_POOL)]
        reranked = False
        if self._reranker is not None:
            if len(pool) > 1:
                try:
                    order = await self._reranker.rerank(
                        query, [entry.text for entry in pool], top_n=len(pool)
                    )
                    ranked = sorted(order, key=lambda pair: (-pair[1], pair[0]))
                    if {index for index, _ in ranked} != set(range(len(pool))) or len(ranked) != len(pool):
                        raise EngineFailed("The reranker returned an incomplete or invalid ranking.")
                    pool = [replace(pool[index], score=score) for index, score in ranked]
                    reranked = True
                except Exception:
                    warnings.append("Reranking failed; results are in the fused order.")
        else:
            warnings.append("Reranking is off; results are in the fused order.")

        return SearchResult(
            hits=tuple(pool[:top_k]),
            reranked=reranked,
            warnings=tuple(warnings),
        )

    # ---- reindex -----------------------------------------------------------

    async def reindex(self, owner: str | None, collection_id: str) -> Collection:
        """Re-embed every stored chunk text of a collection with the current embedder.

        Everything is embedded first and swapped in one transaction, so a failure
        leaves the old vectors and model in place.
        """
        await self._ensure_ready()
        await self._writable_collection(_owner_key(owner), collection_id)
        rows = await asyncio.to_thread(self._store.collection_chunks, collection_id)
        vectors, model, dim = [], None, None
        if rows:
            vectors, model, dim = await self._embed_texts([row["text"] for row in rows])
        await asyncio.to_thread(
            self._store.replace_vectors,
            collection_id, [row["id"] for row in rows], vectors, model, dim,
        )
        updated = await asyncio.to_thread(self._store.get_collection, collection_id)
        documents_n, chunks_n = await asyncio.to_thread(
            self._one_collection_count_sync, collection_id
        )
        return _collection_from_row(updated, documents=documents_n, chunks=chunks_n)

    async def counts(self) -> dict:
        """Totals over the whole store: collections, documents and chunks."""
        await self._ensure_ready()
        return await asyncio.to_thread(self._store.total_counts)

    # ---- internals ---------------------------------------------------------

    async def _readable_collection(self, owner_key: str, collection_id: str) -> object:
        """The collection row when the owner may see it.

        A private collection of another owner is ``NotFound``, never a
        permission error: its existence is not revealed.
        """
        row = await asyncio.to_thread(self._store.get_collection, collection_id)
        if row is None or (owner_key and row["owner"] != owner_key and not row["shared"]):
            raise NotFound("That collection does not exist.")
        return row

    async def _writable_collection(self, owner_key: str, collection_id: str) -> object:
        row = await self._readable_collection(owner_key, collection_id)
        if owner_key and row["owner"] != owner_key:
            raise PermissionDenied("Only the owner can change a collection.")
        return row

    async def _extract(self, source: str, data: bytes) -> list:
        """Read a file into text segments through the Lens."""
        try:
            return await extract(source, data, self._lens, max_chars=self._max_document_chars)
        except ArchivistError:
            raise
        except Exception as error:
            raise EngineFailed("The file could not be read.") from error

    async def _add_segments(
        self, collection: object, segments: list, *, title: str, source: str
    ) -> Document:
        chunks = await asyncio.to_thread(chunking.chunk_segments, segments)
        if not chunks:
            raise FileRejected("No readable text was found in that document.")
        # Every limit is checked before any model runs.
        existing = await asyncio.to_thread(
            self._store.collection_chunk_count, collection["id"]
        )
        if existing + len(chunks) > self._max_chunks:
            raise LimitExceeded(f"The collection would exceed {self._max_chunks} chunks.")
        embedding = None
        if self._embedder is not None:
            vectors, model, dim = await self._embed_texts([chunk["text"] for chunk in chunks])
            for chunk, vector in zip(chunks, vectors):
                chunk["vector"] = vector
            embedding = (model, dim)
        row = await asyncio.to_thread(
            self._store.insert_document,
            collection_id=collection["id"],
            title=title,
            source=source,
            chunks=chunks,
            max_chunks=self._max_chunks,
            embedding=embedding,
        )
        return _document_from_row(row)

    async def _embed_texts(self, texts: list[str]) -> tuple[list[np.ndarray], str, int]:
        """Embed in batches and require a consistent model and dimension across replies."""
        metadata = None
        vectors: list[np.ndarray] = []
        for start in range(0, len(texts), _BATCH):
            batch = texts[start : start + _BATCH]
            try:
                embedding = await self._embedder.embed(batch, query=False)
                rows = _embedding_vectors(embedding, len(batch))
            except ArchivistError:
                raise
            except Exception as error:
                raise EngineFailed("The embedding model could not embed the document.") from error
            current = (embedding.model, len(rows[0]))
            if metadata is not None and metadata != current:
                raise EngineFailed("The embedding model or dimension changed during embedding.")
            metadata = current
            vectors.extend(_l2_normalize(row) for row in rows)
        if metadata is None:
            raise EngineFailed("There is no text to embed.")
        return vectors, *metadata

    async def _collection_counts(self) -> dict:
        """(documents, chunks) per collection id, for listings."""
        rows = await asyncio.to_thread(self._store.collection_counts)
        return {
            row["collection_id"]: (row["documents"], row["chunks"]) for row in rows
        }

    def _one_collection_count_sync(self, collection_id: str) -> tuple[int, int]:
        """(documents, chunks) of one collection; runs in a thread."""
        with closing(self._store._connect()) as db:
            row = db.execute(
                "SELECT c.id AS collection_id, "
                "(SELECT COUNT(*) FROM documents d WHERE d.collection_id = c.id) AS documents, "
                "(SELECT COUNT(*) FROM chunks k WHERE k.collection_id = c.id) AS chunks "
                "FROM collections c WHERE c.id = ?",
                (collection_id,),
            ).fetchone()
        return (row["documents"], row["chunks"]) if row is not None else (0, 0)


def _embedding_vectors(embedding: Embedding, expected: int) -> list[np.ndarray]:
    """The reply's rows as float32 arrays; EngineFailed on a shape mismatch."""
    if not isinstance(embedding.model, str) or not embedding.model.strip():
        raise EngineFailed("The embedding model returned no valid model ID.")
    vectors = embedding.vectors
    if not isinstance(vectors, list) or len(vectors) != expected:
        raise EngineFailed("The embedding model returned the wrong number of vectors.")
    dim = None
    out: list[np.ndarray] = []
    for vector in vectors:
        try:
            with np.errstate(over="ignore", invalid="ignore"):
                array = np.asarray(vector, dtype=np.float32)
        except (TypeError, ValueError, OverflowError) as error:
            raise EngineFailed("The embedding model returned an invalid vector.") from error
        if array.ndim != 1 or array.size == 0 or not np.isfinite(array).all():
            raise EngineFailed("The embedding model returned vectors of a bad shape.")
        if dim is None:
            dim = array.size
        elif array.size != dim:
            raise EngineFailed("The embedding model returned vectors of mixed dimensions.")
        out.append(array)
    return out


def _l2_normalize(vector: np.ndarray) -> np.ndarray:
    scale = float(np.max(np.abs(vector)))
    if scale > 0.0:
        vector = vector / np.float32(scale)
        vector = vector / np.linalg.norm(vector)
    return vector


def _fuse(keyword_rows: Sequence, vector_rows: Sequence):
    """Merge BM25 and cosine ranks by reciprocal rank fusion."""
    scores: dict[int, float] = {}
    best = {}
    for ranks in (keyword_rows, (row for row in vector_rows if row["similarity"] is not None)):
        for position, row in enumerate(ranks):
            chunk_id = row["chunk_id"]
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (_RRF_K + position + 1)
            best.setdefault(chunk_id, row)

    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return [
        Hit(
            text=row["text"],
            score=score,
            document_id=row["document_id"],
            title=row["title"],
            collection_id=row["collection_id"],
            collection=row["collection_name"],
            page=row["page"],
        )
        for chunk_id, score in ranked
        for row in (best[chunk_id],)
    ]


def _owner_key(owner: str | None) -> str:
    """The empty owner is the operator, who sees and manages everything."""
    if owner is None:
        return ""
    if not isinstance(owner, str) or not owner.strip():
        raise PermissionDenied("A valid owner is required.")
    return owner.strip()


def _check_name(name: str) -> str:
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= _MAX_NAME:
        raise FileRejected(f"A collection name needs 1 to {_MAX_NAME} characters.")
    return name.strip()


def _collection_from_row(row, *, documents: int, chunks: int) -> Collection:
    return Collection(
        id=row["id"],
        name=row["name"],
        owner=row["owner"],
        shared=bool(row["shared"]),
        embed_model=row["embed_model"] or None,
        documents=documents,
        chunks=chunks,
        created=row["created"],
    )


def _document_from_row(row) -> Document:
    return Document(
        id=row["id"],
        collection_id=row["collection_id"],
        title=row["title"],
        source=row["source"],
        chunks=row["chunks"],
        created=row["created"],
    )
