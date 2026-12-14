"""The Archivist service: HTTP API, MCP server, admin API, settings and tokens around the `scuti_archivist` package.

Copies the settings-store / attempt-gate / first-run / token-middleware patterns from Ranger.
The `scuti_archivist` package is used only through its public interfaces.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import logging
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from scuti_archivist import (
    Archivist,
    ArchivistError,
    BuiltinReranker,
    Conflict,
    EngineFailed,
    FileRejected,
    HttpEmbedder, OpenAIEmbedder,
    HttpReranker,
    LimitExceeded,
    ModelChanged,
    NotFound,
    PermissionDenied,
)
from scuti_archivist.connectors import HarrierEmbedder

from .mcp_server import build_mcp, current_owner
from .mcp_server import _collection_dict as _collection_json
from .mcp_server import _document_dict as _document_json
from .mcp_server import _result_dict as _result_json
from .store import EMBED_MODES, OCR_MODES, PROVIDER_MODES, RERANK_MODES, SettingsStore

logger = logging.getLogger(__name__)

# The wheel carries the page beside this module; a checkout and the image keep it in web/.
_PACKAGED_PAGE = Path(__file__).resolve().parent / "web" / "index.html"
PAGE = _PACKAGED_PAGE if _PACKAGED_PAGE.is_file() else Path(__file__).resolve().parents[3] / "web" / "index.html"
WEB_DIR = PAGE.parent
MAX_BODY_BYTES = 4 * 1024 * 1024  # 4 MB for JSON requests
MIN_PASSWORD = 12
MAX_PASSWORD = 200
MAX_NAME = 80
MAX_REQUESTER = 64
ATTEMPTS = 5
BLOCK_SECONDS = 60.0
HEALTH_TTL = 10.0
_SETTINGS_KEYS = frozenset({
    "embed_mode", "embed_url", "embed_token", "embed_model",
    "rerank_mode", "rerank_url", "rerank_token", "rerank_model",
    "ocr_mode", "ocr_url", "ocr_token", "ocr_model", "max_file_mb", "max_chunks",
})


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class AttemptGate:
    """Checks one password or setup code at a time and blocks after too many wrong ones."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = asyncio.Lock()
        self._failures: list[float] = []

    async def check(self, verify: Callable[[], bool]) -> None:
        """Run the blocking `verify`; raise ApiError 401 when it fails, 429 while blocked."""
        async with self._lock:  # parallel guesses cannot slip past the count
            now = self._clock()
            self._failures = [at for at in self._failures if now - at < BLOCK_SECONDS]
            if len(self._failures) >= ATTEMPTS:
                raise ApiError(429, "Too many wrong tries. Wait a minute.")
            if not await asyncio.to_thread(verify):
                self._failures.append(now)
                raise ApiError(401, "Wrong password or setup code.")


class Holder:
    """An Archivist, the connectors it was built with, and a count of in-flight calls.

    A rebuild swaps the holder first and closes the old one only when its running
    calls have finished, so a settings change never pulls a model out from under
    a call and a collection's data (one SQLite file) survives untouched.
    """

    def __init__(self, archivist: Archivist, parts: dict) -> None:
        self.archivist = archivist
        self.parts = parts  # {"embed": connector, "rerank": connector|None, "ocr": connector|None}
        self._lock = asyncio.Lock()
        self._running = 0
        self._idle = asyncio.Event()
        self._idle.set()

    async def call(self, method: Callable[..., Awaitable], /, *args: Any, **kwargs: Any):
        async with self._lock:
            self._running += 1
            self._idle.clear()
        try:
            return await method(*args, **kwargs)
        finally:
            async with self._lock:
                self._running -= 1
                if self._running == 0:
                    self._idle.set()

    async def close(self) -> None:
        await self._idle.wait()
        await self.archivist.close()


def _error_status(error: ArchivistError) -> int:
    """Map Archivist error types to HTTP status codes."""
    if isinstance(error, ModelChanged):  # before Conflict: ModelChanged is a Conflict subclass
        return 409
    if isinstance(error, Conflict):
        return 409
    if isinstance(error, LimitExceeded):
        return 413
    if isinstance(error, FileRejected):
        return 415
    if isinstance(error, EngineFailed):
        return 503
    if isinstance(error, PermissionDenied):
        return 403
    if isinstance(error, NotFound):
        return 404
    return 422


def _new_password(value) -> str:
    # Printable ASCII only: the password travels in a request header.
    if not (isinstance(value, str) and MIN_PASSWORD <= len(value) <= MAX_PASSWORD
            and value.isascii() and value.isprintable() and value == value.strip()):
        raise ApiError(422, f"Use {MIN_PASSWORD} to {MAX_PASSWORD} letters, digits or symbols, "
                            "without spaces at the ends.")
    return value


async def _body(request: Request) -> dict:
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise ApiError(413, "The request is too large.")
    if not body:
        return {}
    try:
        data = json.loads(bytes(body))
    except ValueError:
        raise ApiError(422, "Send a JSON object.") from None
    if not isinstance(data, dict):
        raise ApiError(422, "Send a JSON object.")
    return data


def _token_from_request(request: Request) -> str:
    """The caller's token: Authorization: Bearer or X-Internal-Token."""
    auth = request.headers.get("authorization", "")
    scheme, _, token = auth.partition(" ")
    if scheme.lower() == "bearer" and token.strip():
        return token.strip()
    return request.headers.get("x-internal-token", "").strip()


def _token_from_scope(scope: dict) -> str:
    headers = dict(scope.get("headers") or {})
    auth = headers.get(b"authorization", b"").decode("latin-1")
    scheme, _, token = auth.partition(" ")
    if scheme.lower() == "bearer" and token.strip():
        return token.strip()
    return headers.get(b"x-internal-token", b"").decode("latin-1").strip()


def _route_path(scope: dict) -> str:
    """The path without the mount's root_path, so a proxied prefix cannot dodge the token check."""
    path, root = scope.get("path", ""), scope.get("root_path", "")
    if root and (path == root or path.startswith(root + "/")):
        return path[len(root):]
    return path


def _protected(path: str) -> bool:
    return path == "/mcp" or path.startswith("/mcp/") or path.startswith("/api/")


class App:
    """Holds the Archivist, its settings, the download state and every route."""

    def __init__(self, store: SettingsStore, data_dir: Path, internal_token: str = "") -> None:
        self._store = store
        self._data_dir = data_dir
        self._models_dir = data_dir / "models"
        self._internal_token = internal_token or ""
        self._gate = AttemptGate()
        self._setup_gate = AttemptGate()
        self._setup_lock = asyncio.Lock()
        self._holder_lock = asyncio.Lock()
        self._holder: Holder | None = None
        self._settings = None
        self._closing: set[asyncio.Task] = set()
        self._health_lock = asyncio.Lock()
        self._health_value: dict | None = None
        self._health_time = 0.0
        self._downloading: str | None = None
        self._download_lock = asyncio.Lock()
        self._download_task: asyncio.Task | None = None

    # --- lifecycle -----------------------------------------------------------

    async def start(self) -> None:
        settings = await asyncio.to_thread(self._store.archivist_settings)
        holder = self._build(settings)
        async with self._holder_lock:
            self._holder = holder
            self._settings = settings
        # Prepares the database and load order before a status check or download touches OCR.
        await holder.call(holder.archivist.counts)

    async def stop(self) -> None:
        # Cancel first: closing the connectors waits for calls that are still running.
        if self._download_task and not self._download_task.done():
            self._download_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._download_task
        async with self._holder_lock:
            holder, self._holder = self._holder, None
        if holder:
            await holder.close()
        await asyncio.gather(*self._closing, return_exceptions=True)

    def _build(self, settings) -> Holder:
        embedder = self._embedder_of(settings)
        reranker = self._reranker_of(settings)
        lens, ocr = self._ocr_of(settings)
        archivist = Archivist(
            path=self._data_dir / "archivist.db",
            embedder=embedder,
            reranker=reranker,
            lens=lens,
            models_dir=self._models_dir,
            max_file_bytes=settings.max_file_bytes,
            max_chunks=settings.max_chunks,
        )
        return Holder(archivist, {"embed": embedder, "rerank": reranker, "ocr": ocr})

    def _embedder_of(self, settings):
        """HTTP mode with an address uses HttpEmbedder; anything else is the built-in."""
        if settings.embed_mode == "openai":
            return OpenAIEmbedder(settings.embed_model, settings.embed_token, settings.embed_url)
        if settings.embed_mode == "http" and settings.embed_url:
            return HttpEmbedder(settings.embed_url, token=settings.embed_token, model=settings.embed_model)
        return HarrierEmbedder(self._models_dir / "harrier")

    def _reranker_of(self, settings):
        if settings.rerank_mode == "off":
            return None
        if settings.rerank_mode == "http" and settings.rerank_url:
            return HttpReranker(settings.rerank_url, token=settings.rerank_token, model=settings.rerank_model)
        return BuiltinReranker(self._models_dir / "qwen3-reranker")

    def _ocr_of(self, settings):
        """(Lens, connector) for file reading: built-in Paddle, an HTTP OCR service, or (None, None)."""
        if settings.ocr_mode == "off":
            return None, None
        from scuti_lens import Lens

        paddle_dir = self._models_dir / "paddle"
        if settings.ocr_mode in PROVIDER_MODES:
            import scuti_lens

            name = "OpenAIConnector" if settings.ocr_mode == "openai" else "AnthropicConnector"
            connector = getattr(scuti_lens, name)(settings.ocr_model, settings.ocr_token, settings.ocr_url)
        elif settings.ocr_mode == "http" and settings.ocr_url:
            from scuti_lens import HttpConnector

            connector = HttpConnector(settings.ocr_url, token=settings.ocr_token)
        else:
            from scuti_lens import PaddleConnector

            connector = PaddleConnector(paddle_dir)
        lens = Lens(
            connector,
            models_dir=str(paddle_dir),
            max_pages=500,
            max_bytes=settings.max_file_bytes,
            max_result_chars=2_000_000,  # the Archivist document limit
            timeout_s=600,
        )
        return lens, connector

    async def _rebuild(self) -> None:
        """Swap in a freshly built Archivist and close the old one after its running calls finish."""
        async with self._holder_lock:
            settings = await asyncio.to_thread(self._store.archivist_settings)
            new_holder = self._build(settings)
            old = self._holder
            self._holder = new_holder
            self._settings = settings
            self._health_value = None
        if old:  # in the background: saving must not wait for running calls
            task = asyncio.create_task(old.close())
            self._closing.add(task)
            task.add_done_callback(self._closing.discard)

    def _holder_ready(self) -> Holder:
        holder = self._holder
        if holder is None:
            raise ApiError(503, "The service is starting; try again shortly.")
        return holder

    # --- owner resolution ------------------------------------------------------

    async def _owner_of_token(self, token: str, requester: str) -> str:
        """`token:<id>` for a named token, `user:<name>` only for a delegating token with a requester."""
        if not token:
            return ""
        if self._internal_token and hmac.compare_digest(token.encode(), self._internal_token.encode()):
            return "token:internal"
        info = await asyncio.to_thread(self._store.get_token_info, token)
        if info is None:
            return ""
        name = requester.strip()
        if info.get("delegate") and len(name) > MAX_REQUESTER:
            raise ApiError(422, "The requester name is too long.")
        if info.get("delegate") and name:
            return f"user:{name}"
        return f"token:{info['id']}"

    async def _owner_of_request(self, request: Request) -> str:
        return await self._owner_of_token(
            _token_from_request(request), request.headers.get("x-requester-username", ""),
        )

    # --- call helpers ------------------------------------------------------------

    async def _call_owned(self, request: Request, operation: Callable[[Archivist, str], Awaitable]):
        """Run one Archivist call as the caller's owner; ArchivistError becomes ApiError."""
        owner = await self._owner_of_request(request)
        if not owner:
            raise ApiError(403, "No caller identity for this request.")
        holder = self._holder_ready()
        try:
            return await holder.call(operation, holder.archivist, owner)
        except ArchivistError as error:
            raise ApiError(_error_status(error), str(error)) from None

    async def _call_operator(self, operation: Callable[[Archivist, None], Awaitable]):
        """Run one Archivist call as the operator (owner None), for the admin library."""
        holder = self._holder_ready()
        try:
            return await holder.call(operation, holder.archivist, None)
        except ArchivistError as error:
            raise ApiError(_error_status(error), str(error)) from None

    async def mcp_call(self, requester: str, operation: Callable[[Archivist, str], Awaitable]):
        """Run one Archivist call for an MCP tool: resolve the owner from the request's token
        and the tool call's requester meta; failures become ToolErrors."""
        from mcp.server.fastmcp.exceptions import ToolError

        try:
            owner = await self._owner_of_token(current_owner.get(), requester)
            if not owner:
                raise ToolError("Send a valid API token.")
            holder = self._holder_ready()
            return await holder.call(operation, holder.archivist, owner)
        except ArchivistError as error:
            raise ToolError(str(error)) from None
        except ApiError as error:
            raise ToolError(error.message) from None
        except ToolError:
            raise
        except Exception as error:
            # Type only: exception text may carry paths, URLs or tokens.
            logger.warning("MCP call failed: %s", type(error).__name__)
            raise ToolError("The Archivist could not complete the request.") from None

    async def _admin(self, request: Request) -> None:
        password = request.headers.get("x-admin-password", "")
        if not password:
            raise ApiError(401, "Sign in first.")
        await self._gate.check(lambda: self._store.check_password(password))

    # --- static page and health -------------------------------------------------

    async def page(self, request: Request) -> Response:
        if PAGE.exists():
            return FileResponse(PAGE, headers={"Cache-Control": "no-store"})
        return JSONResponse({"error": "The admin page is not installed."}, status_code=404)

    async def web_file(self, request: Request) -> Response:
        """Any other file under web/ by name, no traversal."""
        name = request.path_params.get("path", "")
        candidate = (WEB_DIR / name).resolve()
        try:
            candidate.relative_to(WEB_DIR.resolve())
        except ValueError:
            raise ApiError(404, "No such file.") from None
        if not candidate.is_file():
            raise ApiError(404, "No such file.")
        return FileResponse(candidate, headers={"Cache-Control": "no-store"})

    async def health(self, request: Request) -> Response:
        async with self._health_lock:
            now = time.monotonic()
            if self._health_value is not None and now - self._health_time < HEALTH_TTL:
                return JSONResponse(self._health_value)
            ready = False
            holder = self._holder
            if holder is not None:
                embedder = holder.parts.get("embed")
                if embedder is not None:
                    try:
                        ready = bool(await asyncio.wait_for(embedder.ready(), timeout=4.0))
                    except Exception:
                        ready = False
            value = {"status": "ok", "ready": ready}
            self._health_value = value
            self._health_time = now
            return JSONResponse(value)

    # --- token API ----------------------------------------------------------------

    async def api_collections(self, request: Request) -> Response:
        if request.method == "POST":
            data = await _body(request)
            name = data.get("name")
            shared = data.get("shared", False)
            if not isinstance(shared, bool):
                raise ApiError(422, "shared must be true or false.")
            collection = await self._call_owned(
                request, lambda a, o: a.create_collection(o, name, shared=shared),
            )
            return JSONResponse(_collection_json(collection))
        collections = await self._call_owned(request, lambda a, o: a.list_collections(o))
        return JSONResponse({"collections": [_collection_json(c) for c in collections]})

    async def api_collection(self, request: Request) -> Response:
        collection_id = request.path_params["id"]
        if request.method == "PATCH":
            data = await _body(request)
            shared = data.get("shared")
            if not isinstance(shared, bool):
                raise ApiError(422, "Send shared as true or false.")
            collection = await self._call_owned(
                request, lambda a, o: a.update_collection(o, collection_id, shared=shared),
            )
            return JSONResponse(_collection_json(collection))
        await self._call_owned(request, lambda a, o: a.delete_collection(o, collection_id))
        return JSONResponse({"ok": True})

    async def api_documents(self, request: Request) -> Response:
        collection_id = request.path_params["id"]
        documents = await self._call_owned(
            request, lambda a, o: a.list_documents(o, collection_id),
        )
        return JSONResponse({"documents": [_document_json(d) for d in documents]})

    async def api_files(self, request: Request) -> Response:
        collection_id = request.path_params["id"]
        filename = request.query_params.get("name", "")
        if not filename:
            raise ApiError(422, "Send the file name in the name query parameter.")
        limit = self._settings.max_file_bytes if self._settings else 20 * 1024 * 1024
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > limit:
                raise ApiError(413, "The file is too large.")
        document = await self._call_owned(
            request, lambda a, o: a.add_file(o, collection_id, filename, bytes(data)),
        )
        return JSONResponse(_document_json(document))

    async def api_texts(self, request: Request) -> Response:
        collection_id = request.path_params["id"]
        data = await _body(request)
        title, text = data.get("title"), data.get("text")
        if not isinstance(title, str) or not isinstance(text, str):
            raise ApiError(422, "Send title and text.")
        document = await self._call_owned(
            request, lambda a, o: a.add_text(o, collection_id, title, text),
        )
        return JSONResponse(_document_json(document))

    async def api_reindex(self, request: Request) -> Response:
        collection_id = request.path_params["id"]
        collection = await self._call_owned(request, lambda a, o: a.reindex(o, collection_id))
        return JSONResponse(_collection_json(collection))

    async def api_document_delete(self, request: Request) -> Response:
        document_id = request.path_params["id"]
        await self._call_owned(request, lambda a, o: a.delete_document(o, document_id))
        return JSONResponse({"ok": True})

    async def api_search(self, request: Request) -> Response:
        return await self._search(request, operator=False)

    async def _search(self, request: Request, *, operator: bool) -> Response:
        data = await _body(request)
        query = data.get("query")
        collection_id = data.get("collection_id")
        top_k = data.get("top_k", 5)
        if not isinstance(query, str):
            raise ApiError(422, "Send a query.")
        if collection_id is not None and not isinstance(collection_id, str):
            raise ApiError(422, "collection_id must be text.")
        if collection_id == "":
            collection_id = None  # an empty id means every readable collection
        if not isinstance(top_k, int) or isinstance(top_k, bool):
            raise ApiError(422, "top_k must be a whole number.")
        async def operation(a, owner):
            return await a.search(owner, query, collection_id=collection_id, top_k=top_k)

        result = (await self._call_operator(operation) if operator
                  else await self._call_owned(request, operation))
        return JSONResponse(_result_json(result))

    # --- admin -------------------------------------------------------------------

    async def admin_state(self, request: Request) -> Response:
        return JSONResponse({"needs_setup": not await asyncio.to_thread(self._store.has_password)})

    async def admin_setup(self, request: Request) -> Response:
        data = await _body(request)
        async with self._setup_lock:
            if await asyncio.to_thread(self._store.has_password):
                raise ApiError(409, "A password is already set.")
            code = str(data.get("code") or "").strip()
            await self._setup_gate.check(lambda: self._store.check_setup_code(code))
            await asyncio.to_thread(self._store.set_password, _new_password(data.get("password")))
        return JSONResponse({"ok": True})

    async def admin_settings(self, request: Request) -> Response:
        await self._admin(request)
        if request.method == "PUT":
            await self._save_settings(await _body(request))
        s = await asyncio.to_thread(self._store.archivist_settings)
        return JSONResponse({
            "embed_mode": s.embed_mode,
            "embed_url": s.embed_url if _valid_backend_url(s.embed_url) else "",
            "embed_token_set": bool(s.embed_token),
            "embed_model": s.embed_model,
            "rerank_mode": s.rerank_mode,
            "rerank_url": s.rerank_url if _valid_backend_url(s.rerank_url) else "",
            "rerank_token_set": bool(s.rerank_token),
            "rerank_model": s.rerank_model,
            "ocr_mode": s.ocr_mode,
            "ocr_url": s.ocr_url if _valid_backend_url(s.ocr_url) else "",
            "ocr_token_set": bool(s.ocr_token),
            "ocr_model": s.ocr_model,
            "max_file_mb": s.max_file_mb,
            "max_chunks": s.max_chunks,
        })

    async def _save_settings(self, data: dict) -> None:
        _validate_settings(data)
        values = {key: data[key] for key in _SETTINGS_KEYS if key in data}
        saved = await asyncio.to_thread(self._store.archivist_settings)
        for job in ("embed", "ocr"):
            mode = values.get(f"{job}_mode", getattr(saved, f"{job}_mode"))
            if mode in PROVIDER_MODES and not values.get(f"{job}_model", getattr(saved, f"{job}_model")).strip():
                raise ApiError(422, f"{job}_model is needed for that API.")
        await asyncio.to_thread(self._store.save_settings, **values)
        await self._rebuild()

    async def admin_tokens(self, request: Request) -> Response:
        await self._admin(request)
        if request.method == "GET":
            return JSONResponse({"tokens": await asyncio.to_thread(self._store.list_tokens)})
        data = await _body(request)
        name = data.get("name")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= MAX_NAME:
            raise ApiError(422, f"The name takes 1 to {MAX_NAME} characters.")
        delegate = data.get("delegate", False)
        if not isinstance(delegate, bool):
            raise ApiError(422, "delegate must be true or false.")
        token_id, token = await asyncio.to_thread(
            self._store.create_token, name.strip(), delegate=delegate,
        )
        return JSONResponse({"id": token_id, "token": token}, headers={"Cache-Control": "no-store"})

    async def admin_token_delete(self, request: Request) -> Response:
        await self._admin(request)
        if not await asyncio.to_thread(self._store.revoke_token, request.path_params["id"]):
            raise ApiError(404, "No such token.")
        return JSONResponse({"ok": True})

    async def admin_password(self, request: Request) -> Response:
        await self._admin(request)
        data = await _body(request)
        await asyncio.to_thread(self._store.set_password, _new_password(data.get("password")))
        return JSONResponse({"ok": True})

    async def admin_status(self, request: Request) -> Response:
        await self._admin(request)
        counts = {"collections": 0, "documents": 0, "chunks": 0}
        ready = {"embed": False, "rerank": False, "ocr": False}
        holder = self._holder
        if holder is not None:
            try:
                counts = await holder.call(holder.archivist.counts)
            except ArchivistError:
                pass

            async def probe(name: str, part) -> tuple[str, bool]:
                if part is None:
                    return name, False
                try:
                    return name, bool(await asyncio.wait_for(part.ready(), timeout=4.0))
                except Exception:
                    return name, False

            for name, value in await asyncio.gather(
                probe("embed", holder.parts.get("embed")),
                probe("rerank", holder.parts.get("rerank")),
                probe("ocr", holder.parts.get("ocr")),
            ):
                ready[name] = value
        return JSONResponse({
            "ready": ready,
            "collections": counts.get("collections", 0),
            "documents": counts.get("documents", 0),
            "chunks": counts.get("chunks", 0),
            "downloading": self._downloading,
        })

    async def admin_download(self, request: Request) -> Response:
        await self._admin(request)
        data = await _body(request)
        which = data.get("which")
        if which not in ("embed", "rerank", "ocr"):
            raise ApiError(422, "which must be embed, rerank or ocr.")
        async with self._download_lock:
            if self._downloading is not None:
                raise ApiError(409, "A download is already running.")
            self._downloading = which
            self._download_task = asyncio.create_task(self._download(which))
        return JSONResponse({"ok": True}, status_code=202)

    async def _download(self, which: str) -> None:
        try:
            holder = self._holder_ready()
            part = holder.parts.get(which)
            if part is not None and hasattr(part, "download"):
                # Counted as in-flight work: a rebuild waits for it before closing the connectors.
                await holder.call(part.download)
        except ArchivistError as error:
            logger.warning("Download of %s failed: %s", which, error)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Download of %s failed", which)
        finally:
            self._downloading = None

    # --- admin library (operator: owner None; new collections owned "admin") ----------

    async def admin_library(self, request: Request) -> Response:
        """The same paths as every /api route above, acting as the operator."""
        await self._admin(request)
        tail = "/" + request.path_params.get("path", "")
        parts = [p for p in tail.split("/") if p]

        if parts == ["search"]:
            if request.method != "POST":
                raise ApiError(405, "Use POST to search.")
            return await self._search(request, operator=True)

        if parts == ["collections"]:
            if request.method not in ("GET", "HEAD", "POST"):
                raise ApiError(405, "Use GET or POST for collections.")
            if request.method == "POST":
                data = await _body(request)
                name = data.get("name")
                shared = data.get("shared", False)
                if not isinstance(shared, bool):
                    raise ApiError(422, "shared must be true or false.")
                collection = await self._call_operator(
                    lambda a, o: a.create_collection("admin", name, shared=shared),
                )
                return JSONResponse(_collection_json(collection))
            collections = await self._call_operator(lambda a, o: a.list_collections(o))
            return JSONResponse({"collections": [_collection_json(c) for c in collections]})

        if len(parts) == 2 and parts[0] == "collections":
            collection_id = parts[1]
            if request.method == "PATCH":
                data = await _body(request)
                shared = data.get("shared")
                if not isinstance(shared, bool):
                    raise ApiError(422, "Send shared as true or false.")
                collection = await self._call_operator(
                    lambda a, o: a.update_collection(o, collection_id, shared=shared),
                )
                return JSONResponse(_collection_json(collection))
            if request.method != "DELETE":
                raise ApiError(405, "Use PATCH or DELETE for a collection.")
            await self._call_operator(lambda a, o: a.delete_collection(o, collection_id))
            return JSONResponse({"ok": True})

        if len(parts) == 3 and parts[0] == "collections" and parts[2] == "documents":
            if request.method not in ("GET", "HEAD"):
                raise ApiError(405, "Method not allowed for this route.")
            documents = await self._call_operator(lambda a, o: a.list_documents(o, parts[1]))
            return JSONResponse({"documents": [_document_json(d) for d in documents]})

        if len(parts) == 3 and parts[0] == "collections" and parts[2] == "files":
            if request.method not in ("POST",):
                raise ApiError(405, "Method not allowed for this route.")
            filename = request.query_params.get("name", "")
            if not filename:
                raise ApiError(422, "Send the file name in the name query parameter.")
            limit = self._settings.max_file_bytes if self._settings else 20 * 1024 * 1024
            data = bytearray()
            async for chunk in request.stream():
                data += chunk
                if len(data) > limit:
                    raise ApiError(413, "The file is too large.")
            document = await self._call_operator(
                lambda a, o: a.add_file(o, parts[1], filename, bytes(data)),
            )
            return JSONResponse(_document_json(document))

        if len(parts) == 3 and parts[0] == "collections" and parts[2] == "texts":
            if request.method not in ("POST",):
                raise ApiError(405, "Method not allowed for this route.")
            data = await _body(request)
            title, text = data.get("title"), data.get("text")
            if not isinstance(title, str) or not isinstance(text, str):
                raise ApiError(422, "Send title and text.")
            document = await self._call_operator(lambda a, o: a.add_text(o, parts[1], title, text))
            return JSONResponse(_document_json(document))

        if len(parts) == 3 and parts[0] == "collections" and parts[2] == "reindex":
            if request.method not in ("POST",):
                raise ApiError(405, "Method not allowed for this route.")
            collection = await self._call_operator(lambda a, o: a.reindex(o, parts[1]))
            return JSONResponse(_collection_json(collection))

        if len(parts) == 2 and parts[0] == "documents":
            if request.method != "DELETE":
                raise ApiError(405, "Use DELETE to remove a document.")
            await self._call_operator(lambda a, o: a.delete_document(o, parts[1]))
            return JSONResponse({"ok": True})

        raise ApiError(404, "No such route.")


def _valid_backend_url(value: str) -> bool:
    if not value:
        return True
    try:
        url = urlsplit(value)
        return (url.scheme in ("http", "https") and bool(url.hostname)
                and url.username is None and url.password is None
                and not url.query and not url.fragment
                and (url.port is None or 0 < url.port <= 65535))
    except ValueError:
        return False


def _validate_settings(data: dict) -> None:
    if "embed_mode" in data and data["embed_mode"] not in EMBED_MODES:
        raise ApiError(422, "embed_mode must be builtin, http or openai.")
    if "rerank_mode" in data and data["rerank_mode"] not in RERANK_MODES:
        raise ApiError(422, "rerank_mode must be builtin, http or off.")
    if "ocr_mode" in data and data["ocr_mode"] not in OCR_MODES:
        raise ApiError(422, "ocr_mode must be builtin, http, openai, anthropic or off.")
    for key in ("embed_url", "rerank_url", "ocr_url"):
        if key in data:
            value = data[key]
            if not isinstance(value, str):
                raise ApiError(422, f"{key} must be text.")
            if not _valid_backend_url(value):
                raise ApiError(422, f"{key} must be an HTTP(S) base URL without credentials, query or fragment.")
    for key in ("embed_token", "rerank_token", "ocr_token"):
        if key in data:
            value = data[key]
            if not isinstance(value, str) or len(value) > 500:
                raise ApiError(422, f"{key} must be text of at most 500 characters.")
    for key in ("embed_model", "rerank_model", "ocr_model"):
        if key in data and not isinstance(data[key], str):
            raise ApiError(422, f"{key} must be text.")
    if "max_file_mb" in data:
        value = data["max_file_mb"]
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 100:
            raise ApiError(422, "max_file_mb must be a whole number from 1 to 100.")
    if "max_chunks" in data:
        value = data["max_chunks"]
        if isinstance(value, bool) or not isinstance(value, int) or not 1000 <= value <= 5000000:
            raise ApiError(422, "max_chunks must be a whole number from 1000 to 5000000.")


class TokenMiddleware:
    """Require a named API token on /mcp and /api; remember the raw token for owner resolution."""

    def __init__(self, app, store: SettingsStore, internal_token: str = "") -> None:
        self.app = app
        self._store = store
        self._internal_token = internal_token

    async def __call__(self, scope, receive, send):
        if scope.get("type") in ("http", "websocket") and _protected(_route_path(scope)):
            token = _token_from_scope(scope)
            if token and await self._accepted(token):
                owner_token = current_owner.set(token)
                try:
                    await self.app(scope, receive, send)
                    return
                finally:
                    current_owner.reset(owner_token)
            body = b'{"error": "Send a valid API token."}'
            await send({"type": "http.response.start", "status": 401,
                        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)

    async def _accepted(self, token: str) -> bool:
        """True when `token` matches a named token or the internal token (never an empty one)."""
        if not token:
            return False
        if self._internal_token and hmac.compare_digest(token.encode(), self._internal_token.encode()):
            return True
        return await asyncio.to_thread(self._store.check_token, token)


class ErrorMiddleware:
    """Turn ApiError, ArchivistError and unexpected failures into JSON, so no traceback or path ever reaches a caller."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        except ApiError as exc:
            await self._json(exc.status, exc.message, send)
        except ArchivistError as exc:
            await self._json(_error_status(exc), str(exc), send)
        except Exception as exc:
            # Type only: exception text may carry paths, URLs or tokens.
            logger.warning("uncaught error: %s", type(exc).__name__)
            await self._json(500, "Something went wrong.", send)

    @staticmethod
    async def _json(status: int, message: str, send) -> None:
        body = json.dumps({"error": message}).encode("utf-8")
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


def create_app(store: SettingsStore, data_dir: Path, internal_token: str = ""):
    app = App(store, data_dir, internal_token=internal_token)
    base = build_mcp(app).streamable_http_app()

    base.router.routes.extend([
        Route("/", app.page, methods=["GET"]),
        Route("/health", app.health, methods=["GET"]),
        # Admin API (state and setup need no password; the rest check it themselves)
        Route("/admin/api/state", app.admin_state, methods=["GET"]),
        Route("/admin/api/setup", app.admin_setup, methods=["POST"]),
        Route("/admin/api/settings", app.admin_settings, methods=["GET", "PUT"]),
        Route("/admin/api/tokens", app.admin_tokens, methods=["GET", "POST"]),
        Route("/admin/api/tokens/{id}", app.admin_token_delete, methods=["DELETE"]),
        Route("/admin/api/password", app.admin_password, methods=["POST"]),
        Route("/admin/api/status", app.admin_status, methods=["GET"]),
        Route("/admin/api/download", app.admin_download, methods=["POST"]),
        Route("/admin/api/library/{path:path}", app.admin_library,
              methods=["GET", "POST", "PATCH", "DELETE"]),
        # The token API
        Route("/api/collections", app.api_collections, methods=["GET", "POST"]),
        Route("/api/collections/{id}", app.api_collection, methods=["PATCH", "DELETE"]),
        Route("/api/collections/{id}/documents", app.api_documents, methods=["GET"]),
        Route("/api/collections/{id}/files", app.api_files, methods=["POST"]),
        Route("/api/collections/{id}/texts", app.api_texts, methods=["POST"]),
        Route("/api/collections/{id}/reindex", app.api_reindex, methods=["POST"]),
        Route("/api/documents/{id}", app.api_document_delete, methods=["DELETE"]),
        Route("/api/search", app.api_search, methods=["POST"]),
        # Static files: the admin page at /admin (and /), then any other file under web/
        Route("/admin", app.page, methods=["GET"]),
        Route("/admin/{path:path}", app.web_file, methods=["GET"]),
        Route("/{path:path}", app.web_file, methods=["GET"]),
    ])

    # Wrap the MCP app's own lifespan (it may start the session manager) with our start/stop.
    inner_lifespan = base.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(application):
        if not await asyncio.to_thread(store.has_password):
            code = await asyncio.to_thread(store.setup_code)
            print(f"First run: open the admin page and enter the setup code {code}", flush=True)
        async with inner_lifespan(application):
            await app.start()
            try:
                yield
            finally:
                await app.stop()

    base.router.lifespan_context = lifespan
    base.add_middleware(TokenMiddleware, store=store, internal_token=internal_token)
    base.add_middleware(ErrorMiddleware)
    return base
