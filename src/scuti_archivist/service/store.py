"""Settings and secrets in SQLite in the data folder. Blocking calls: run off the event loop.

The admin password is scrypt-hashed and API tokens are SHA-256-hashed (both are only compared).
Remote embedder/reranker/ocr tokens are encrypted with a key file in the data folder.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

_SCRYPT = {"n": 2**14, "r": 8, "p": 1}
EMBED_MODES = ("builtin", "http", "openai")
RERANK_MODES = ("builtin", "http", "off")
OCR_MODES = ("builtin", "http", "openai", "anthropic", "off")
PROVIDER_MODES = ("openai", "anthropic")  # a model name and a key; a blank address is their own


@dataclass(frozen=True)
class Settings:
    embed_mode: str = "builtin"
    embed_url: str = ""
    embed_token: str = ""
    embed_model: str = ""
    rerank_mode: str = "builtin"
    rerank_url: str = ""
    rerank_token: str = ""
    rerank_model: str = ""
    ocr_mode: str = "builtin"
    ocr_url: str = ""
    ocr_token: str = ""
    ocr_model: str = ""
    max_file_mb: int = 20
    max_chunks: int = 100000

    @property
    def max_file_bytes(self) -> int:
        return self.max_file_mb * 1024 * 1024


def _hash_password(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT).hex()


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class SettingsStore:
    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self._path = data_dir / "archivist.db"
        self._cipher = Fernet(self._load_key(data_dir / "secret.key"))
        with closing(self._connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS tokens (id TEXT PRIMARY KEY, name TEXT, "
                       "created INTEGER NOT NULL, token_hash TEXT NOT NULL, delegate INTEGER DEFAULT 0)")

    @staticmethod
    def _load_key(path: Path) -> bytes:
        try:
            handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return path.read_bytes()
        key = Fernet.generate_key()
        with os.fdopen(handle, "wb") as file:
            file.write(key)
        return key

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path, timeout=10)

    def _get(self, name: str) -> str:
        with closing(self._connect()) as db:
            row = db.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
        return row[0] if row else ""

    def _put(self, values: dict[str, str]) -> None:
        with closing(self._connect()) as db, db:
            db.executemany(
                "INSERT INTO settings (name, value) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = excluded.value",
                list(values.items()),
            )

    # --- archivist settings ----------------------------------------------------

    def archivist_settings(self) -> Settings:
        embed_mode = self._get("embed_mode") or "builtin"
        if embed_mode not in EMBED_MODES:
            embed_mode = "builtin"
        rerank_mode = self._get("rerank_mode") or "builtin"
        if rerank_mode not in RERANK_MODES:
            rerank_mode = "builtin"
        ocr_mode = self._get("ocr_mode") or "builtin"
        if ocr_mode not in OCR_MODES:
            ocr_mode = "builtin"
        try:
            max_file_mb = int(self._get("max_file_mb") or "20")
            max_file_mb = max(1, min(100, max_file_mb))
        except ValueError:
            max_file_mb = 20
        try:
            max_chunks = int(self._get("max_chunks") or "100000")
            max_chunks = max(1000, min(5000000, max_chunks))
        except ValueError:
            max_chunks = 100000
        embed_token = self._decrypt_token("embed_token")
        rerank_token = self._decrypt_token("rerank_token")
        ocr_token = self._decrypt_token("ocr_token")
        return Settings(
            embed_mode=embed_mode,
            embed_url=self._get("embed_url"),
            embed_token=embed_token,
            embed_model=self._get("embed_model"),
            rerank_mode=rerank_mode,
            rerank_url=self._get("rerank_url"),
            rerank_token=rerank_token,
            rerank_model=self._get("rerank_model"),
            ocr_mode=ocr_mode,
            ocr_url=self._get("ocr_url"),
            ocr_token=ocr_token,
            ocr_model=self._get("ocr_model"),
            max_file_mb=max_file_mb,
            max_chunks=max_chunks,
        )

    def _encrypt_token(self, token: str) -> str:
        """Encrypt a token for storage; empty string means clear."""
        if not token:
            return ""
        return self._cipher.encrypt(token.encode()).decode()

    def _decrypt_token(self, name: str) -> str:
        sealed = self._get(name)
        try:
            return self._cipher.decrypt(sealed.encode()).decode() if sealed else ""
        except InvalidToken:
            return ""  # the key file was replaced: enter the token again

    def save_settings(self, **values) -> None:
        """Update only the settings that are provided.

        Token fields (`embed_token`, `rerank_token`, `ocr_token`) are write-only:
        absent keeps the saved one, "" removes it. `max_file_mb` and `max_chunks` are whole numbers.
        """
        to_save: dict[str, str] = {}
        # A token belongs to the API it was saved for; it is never sent to another one.
        for job in ("embed", "rerank", "ocr"):
            mode = values.get(f"{job}_mode")
            if mode in (None, "builtin", "off"):
                continue
            if values.get(f"{job}_token") is not None:
                to_save[f"{job}_token_api"] = mode
            elif mode != (self._get(f"{job}_token_api") or "http"):
                to_save[f"{job}_token"] = ""
                to_save[f"{job}_token_api"] = mode
        for key, value in values.items():
            if key.endswith("_token"):
                if value is None:
                    continue  # absent keeps the saved token
                to_save[key] = self._encrypt_token(value) if value else ""
            elif value is not None:
                to_save[key] = str(value)
        self._put(to_save)

    # --- API tokens -----------------------------------------------------------

    def create_token(self, name: str, *, delegate: bool = False) -> tuple[str, str]:
        """Return (id, plaintext) for a new named token. Only its SHA-256 hash is kept."""
        token_id = secrets.token_hex(8)
        token = secrets.token_hex(32)
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT INTO tokens (id, name, created, token_hash, delegate) VALUES (?, ?, ?, ?, ?)",
                (token_id, name, int(time.time()), _sha256(token), 1 if delegate else 0),
            )
        return token_id, token

    def list_tokens(self) -> list[dict]:
        with closing(self._connect()) as db:
            rows = db.execute("SELECT id, name, created, delegate FROM tokens ORDER BY created").fetchall()
        return [{"id": row[0], "name": row[1], "created": row[2], "delegate": bool(row[3])} for row in rows]

    def revoke_token(self, token_id: str) -> bool:
        with closing(self._connect()) as db, db:
            result = db.execute("DELETE FROM tokens WHERE id = ?", (token_id,))
        return result.rowcount > 0

    def check_token(self, token: str) -> bool:
        """True when `token` matches any live token's hash."""
        if not token:
            return False
        digest = _sha256(token)
        with closing(self._connect()) as db:
            rows = db.execute("SELECT token_hash FROM tokens").fetchall()
        return any(hmac.compare_digest(row[0], digest) for row in rows)

    def get_token_info(self, token: str) -> dict | None:
        """(id, name, delegate) for a live token, or None. The hash is only compared."""
        if not token:
            return None
        digest = _sha256(token)
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT id, name, delegate FROM tokens WHERE token_hash = ?", (digest,)
            ).fetchone()
        if row:
            return {"id": row[0], "name": row[1], "delegate": bool(row[2])}
        return None

    # --- admin password and first-run setup ------------------------------------

    def has_password(self) -> bool:
        return bool(self._get("password"))

    def setup_code(self) -> str:
        """The one-time code for choosing the first password, made when needed."""
        with closing(self._connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO settings (name, value) VALUES ('setup_code', ?)", (secrets.token_hex(8),))
        return self._get("setup_code")

    def check_setup_code(self, code: str) -> bool:
        saved = self._get("setup_code")
        return bool(saved) and hmac.compare_digest(saved.encode(), code.encode())

    def set_password(self, password: str) -> None:
        salt = secrets.token_bytes(16)
        self._put({"password": f"{salt.hex()}:{_hash_password(password, salt)}"})
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM settings WHERE name = 'setup_code'")

    def check_password(self, password: str) -> bool:
        salt, _, digest = self._get("password").partition(":")
        if not digest:
            return False
        return hmac.compare_digest(digest, _hash_password(password, bytes.fromhex(salt)))

    def reset_password(self) -> str:
        """Forget the password and return a new setup code."""
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM settings WHERE name IN ('password', 'setup_code')")
        return self.setup_code()