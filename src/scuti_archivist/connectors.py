"""Connectors: the built-in embedding and reranking models, and HTTP services for both.

Importing this module never imports torch, transformers or a model library; the
built-in classes import theirs inside functions and load once on first use under
a lock. HTTP failures become :class:`EngineFailed` with no URL, token or
upstream text in the message.
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.metadata
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Protocol, Sequence
from urllib.parse import quote

import httpx

from .errors import EngineFailed
from .models import Embedding

_MODELS_TTL_S = 30.0
_MAX_REPLY_BYTES = 64 * 1024 * 1024
_TIMEOUT_S = 110.0
_EMBED_BATCH = 64
_MAX_RERANK_DOCUMENTS = 1000
_MAX_MODEL_ID = 512
_MAX_VECTOR_DIM = 100_000
_BAD_INPUT = (400, 413, 415, 422)


def load_torch_before_paddle() -> None:
    """Windows only: torch fails to load (shm.dll, WinError 127) once PaddlePaddle is in
    the process, so it has to be imported first. Blocking; does nothing without torch."""
    if sys.platform == "win32":
        try:
            importlib.import_module("torch")
        except (ImportError, OSError):
            pass


class Embedder(Protocol):
    """A source of text vectors; ``query`` marks a search query rather than a document."""

    async def embed(self, texts: Sequence[str], *, query: bool = False) -> Embedding: ...

    async def ready(self) -> bool: ...

    async def identity(self) -> str | None: ...

    async def close(self) -> None: ...


class Reranker(Protocol):
    """A source of relevance scores; returns (index, score) best first."""

    async def rerank(self, query: str, documents: Sequence[str], top_n: int) -> list[tuple[int, float]]: ...

    async def ready(self) -> bool: ...

    async def identity(self) -> str | None: ...

    async def close(self) -> None: ...


async def _library(name: str, install_hint: str) -> Any:
    """Import *name* off the event loop; ImportError becomes EngineFailed with the fix."""
    try:
        return await asyncio.to_thread(importlib.import_module, name)
    except ImportError as error:
        raise EngineFailed(install_hint) from error


async def _version(*names: str) -> str | None:
    for name in names:
        try:
            version = await asyncio.to_thread(importlib.metadata.version, name)
            if version:
                return version
        except Exception:
            continue
    return None


async def _in_thread(func: Any, *args: Any) -> Any:
    """``asyncio.to_thread``, but a cancelled caller first waits for the thread,
    so the lock is never released while the model is still working."""
    task = asyncio.ensure_future(asyncio.to_thread(func, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.wait([task])
        raise


class HarrierEmbedder:
    """The built-in Harrier embeddings: weights in *folder*, loaded once on first use.

    It never downloads by itself; call :meth:`download` first when the weights are
    missing. A failed load may be retried on the next use. Safe under concurrency.
    """

    def __init__(self, folder: str | Path) -> None:
        self._folder = Path(folder)
        self._lock = asyncio.Lock()
        self._model: Any | None = None

    async def download(self) -> None:
        """Pull the weights this embedder reads from; safe while the model is loaded."""
        library = await _library(
            "scuti_emb_harrier", "Install scuti-archivist[builtin] to use the built-in model."
        )
        try:
            await library.download(self._folder)
        except Exception as error:
            raise EngineFailed("The built-in model could not be downloaded. Try again.") from error

    async def ready(self) -> bool:
        try:
            library, present = await asyncio.to_thread(self._library_and_weights)
        except Exception:
            return False
        return present and hasattr(library, "Harrier")

    async def embed(self, texts: Sequence[str], *, query: bool = False) -> Embedding:
        async with self._lock:
            model = await self._load()
            library = await _library(
                "scuti_emb_harrier", "Install scuti-archivist[builtin] to use the built-in model."
            )
            instruction = library.DEFAULT_INSTRUCTION if query else None
            try:
                result = await model.embed(list(texts), instruction=instruction)
            except ValueError as error:
                raise EngineFailed("The embedding model rejected that text.") from error
            except Exception as error:
                raise EngineFailed("The embedding model could not embed that text.") from error
        return Embedding(model=library.MODEL_ID, vectors=result.vectors)

    async def identity(self) -> str | None:
        """The model name, or None when the library is not installed."""
        try:
            library = await asyncio.to_thread(importlib.import_module, "scuti_emb_harrier")
        except ImportError:
            return None
        return library.MODEL_ID

    async def close(self) -> None:
        async with self._lock:
            if self._model is None:
                return
            try:
                await self._model.unload()
            except Exception:
                pass
            self._model = None

    async def _load(self) -> Any:
        if self._model is not None:
            return self._model
        library, present = await asyncio.to_thread(self._library_and_weights)
        if not present:
            raise EngineFailed(
                "The built-in model weights are missing. Install scuti-archivist[builtin] "
                "and call download() on the embedder first."
            )
        try:
            self._model = await library.Harrier.load(self._folder, device="auto")
        except Exception as error:
            raise EngineFailed("The built-in model could not be loaded. Try again.") from error
        return self._model

    def _library_and_weights(self) -> tuple[Any, bool]:
        try:
            library = importlib.import_module("scuti_emb_harrier")
        except ImportError:
            return None, False
        base = self._folder
        for name in ("config.json", "tokenizer_config.json", "tokenizer.json"):
            if not (base / name).is_file():
                return library, False
        weights = [path for path in base.glob("*.safetensors") if path.is_file()]
        if not weights:
            return library, False
        for path in weights:
            with path.open("rb") as file:
                if not file.read(1):
                    return library, False
        return library, True


class BuiltinReranker:
    """The built-in Qwen3 reranker: weights in *folder*, loaded once on first use.

    It never downloads by itself; call :meth:`download` first when the weights are
    missing. A failed load may be retried on the next use. Safe under concurrency.
    """

    def __init__(self, folder: str | Path) -> None:
        self._folder = Path(folder)
        self._lock = asyncio.Lock()
        self._model: Any | None = None

    async def download(self) -> None:
        """Pull the weights this reranker reads from; safe while the model is loaded."""
        library = await _library(
            "scuti_rrk_qwen3", "Install scuti-archivist[builtin] to use the built-in model."
        )
        try:
            await library.download(self._folder)
        except Exception as error:
            raise EngineFailed("The built-in model could not be downloaded. Try again.") from error

    async def ready(self) -> bool:
        try:
            library, present = await asyncio.to_thread(self._library_and_weights)
        except Exception:
            return False
        return present and hasattr(library, "Qwen3Reranker")

    async def rerank(self, query: str, documents: Sequence[str], top_n: int) -> list[tuple[int, float]]:
        if not 0 < top_n <= _MAX_RERANK_DOCUMENTS:
            raise EngineFailed("top_n must be from 1 to 1000.")
        if len(documents) > _MAX_RERANK_DOCUMENTS:
            raise EngineFailed("Too many documents to rerank; send at most 1000.")
        async with self._lock:
            model = await self._load()
            try:
                result = await model.rerank(query, list(documents), top_n=top_n)
            except ValueError as error:
                raise EngineFailed("The reranker rejected that query or document.") from error
            except Exception as error:
                raise EngineFailed("The reranker could not score those documents.") from error
        return [(ranked.index, float(ranked.score)) for ranked in result.results]

    async def identity(self) -> str | None:
        """The model name, or None when unknown."""
        version = await _version("scuti-rrk-qwen3", "scuti_rrk_qwen3")
        return f"qwen3-reranker:{version}" if version else None

    async def close(self) -> None:
        async with self._lock:
            if self._model is None:
                return
            try:
                await self._model.unload()
            except Exception:
                pass
            self._model = None

    async def _load(self) -> Any:
        if self._model is not None:
            return self._model
        library, present = await asyncio.to_thread(self._library_and_weights)
        if not present:
            raise EngineFailed(
                "The built-in model weights are missing. Install scuti-archivist[builtin] "
                "and call download() on the reranker first."
            )
        try:
            self._model = await library.Qwen3Reranker.load(self._folder, device="auto")
        except Exception as error:
            raise EngineFailed("The built-in model could not be loaded. Try again.") from error
        return self._model

    def _library_and_weights(self) -> tuple[Any, bool]:
        try:
            library = importlib.import_module("scuti_rrk_qwen3")
        except ImportError:
            return None, False
        base = self._folder
        for name in ("config.json", "tokenizer_config.json"):
            if not (base / name).is_file():
                return library, False
        weights = [path for path in base.glob("*.safetensors") if path.is_file()]
        if not weights:
            return library, False
        for path in weights:
            with path.open("rb") as file:
                if not file.read(1):
                    return library, False
        return library, True


class _Http:
    """Shared HTTP plumbing for the two HTTP connectors."""

    def __init__(
        self,
        url: str,
        token: str = "",
        *,
        timeout_s: float = _TIMEOUT_S,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._url = url.rstrip("/")
        self._token = token
        self._timeout_s = timeout_s
        self._client = client
        self._model: str | None = None
        self._model_at = 0.0

    def _headers(self) -> dict[str, str]:
        headers = {"Accept-Encoding": "identity"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def _new_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout_s, follow_redirects=False)

    async def _request(self, http: httpx.AsyncClient, method: str, path: str, **kwargs):
        """POST/GET to the service; (status, parsed JSON) or EngineFailed. No URL in messages."""
        try:
            async with http.stream(
                method, self._url + path, headers=self._headers(),
                follow_redirects=False, timeout=self._timeout_s, **kwargs
            ) as reply:
                if not 200 <= reply.status_code < 300:
                    return reply.status_code, None
                if reply.headers.get("content-encoding", "identity").lower() != "identity":
                    raise EngineFailed("The model service sent an unsupported reply encoding.")
                if reply.is_stream_consumed:
                    # An injected transport may return an already buffered response.
                    data = reply.content
                    if len(data) > _MAX_REPLY_BYTES:
                        raise EngineFailed("The model service reply is too large.")
                else:
                    data = bytearray()
                    async for chunk in reply.aiter_raw():
                        if len(data) + len(chunk) > _MAX_REPLY_BYTES:
                            raise EngineFailed("The model service reply is too large.")
                        data.extend(chunk)
        except EngineFailed:
            raise
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as error:
            raise EngineFailed("The model service could not be reached.") from error
        try:
            return reply.status_code, await asyncio.to_thread(json.loads, data)
        except (ValueError, RecursionError) as error:
            raise EngineFailed("The model service sent an unreadable reply.") from error

    async def model(self) -> str | None:
        """The service's model name for this connector, kept for 30 s; None when untold."""
        if self._model is not None and time.monotonic() - self._model_at < _MODELS_TTL_S:
            return self._model
        own = self._client is None
        http = self._client if self._client is not None else self._new_client()
        try:
            status, body = await self._request(http, "GET", "/v1/models")
            if not 200 <= status < 300:
                return self._model
            data = body.get("data") if isinstance(body, dict) else None
            if not isinstance(data, list):
                return self._model
            for entry in data:
                if isinstance(entry, dict):
                    candidate = entry.get("id")
                    if isinstance(candidate, str) and 0 < len(candidate) <= _MAX_MODEL_ID:
                        self._model = candidate
                        self._model_at = time.monotonic()
                        return candidate
            return self._model
        except Exception:
            return self._model
        finally:
            if own:
                await http.aclose()

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()


def _valid_vector(vector: Any) -> bool:
    """A list of finite numbers, not too long."""
    if not isinstance(vector, list) or not vector or len(vector) > _MAX_VECTOR_DIM:
        return False
    return all(
        type(value) in (int, float) and math.isfinite(value) for value in vector
    )


class HttpEmbedder:
    """An embeddings HTTP service at *url* (a LocalRouter or the like)."""

    def __init__(
        self,
        url: str,
        token: str = "",
        model: str = "",
        *,
        timeout_s: float = _TIMEOUT_S,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._http = _Http(url, token, timeout_s=timeout_s, client=client)
        self._model = model

    async def embed(self, texts: Sequence[str], *, query: bool = False) -> Embedding:
        texts = list(texts)
        own = self._http._client is None
        http = self._http._client if self._http._client is not None else self._http._new_client()
        try:
            vectors: list[list[float]] | None = None
            reply_model: str | None = None
            for start in range(0, len(texts), _EMBED_BATCH):
                batch = texts[start:start + _EMBED_BATCH]
                payload = self._payload(batch, query)
                status, body = await self._http._request(http, "POST", "/v1/embeddings", json=payload)
                if status in _BAD_INPUT:
                    raise EngineFailed("The model service rejected that text.")
                if not 200 <= status < 300:
                    raise EngineFailed("The model service could not embed that text.")
                if not isinstance(body, dict):
                    raise EngineFailed("The model service sent an unreadable reply.")
                model = body.get("model")
                if model is not None:
                    if not isinstance(model, str) or not 0 < len(model) <= _MAX_MODEL_ID:
                        raise EngineFailed("The model service sent an invalid model ID.")
                    if reply_model is not None and model != reply_model:
                        raise EngineFailed("The model service changed models during embedding.")
                    reply_model = model
                data = body.get("data")
                if not isinstance(data, list) or len(data) != len(batch):
                    raise EngineFailed("The model service sent an unreadable reply.")
                # Reorder by index: services may answer out of order.
                ordered: list[Any] = [None] * len(batch)
                for entry in data:
                    if not isinstance(entry, dict):
                        raise EngineFailed("The model service sent an unreadable reply.")
                    index = entry.get("index")
                    if type(index) is not int or not 0 <= index < len(batch):
                        raise EngineFailed("The model service sent an unreadable reply.")
                    if ordered[index] is not None:
                        raise EngineFailed("The model service sent an unreadable reply.")
                    ordered[index] = entry.get("embedding")
                if any(not _valid_vector(vector) for vector in ordered):
                    raise EngineFailed("The model service sent an unreadable reply.")
                if vectors is None:
                    vectors = ordered
                else:
                    vectors.extend(ordered)
        finally:
            if own:
                await http.aclose()
        if vectors is None:
            raise EngineFailed("Send at least one text to embed.")
        name = reply_model or (self._model or None) or await self._http.model() or "custom"
        return Embedding(model=name, vectors=vectors)

    def _payload(self, batch: list[str], query: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {"input": batch, "input_type": "query" if query else "document"}
        if self._model:
            payload["model"] = self._model
        return payload

    def _ready_path(self) -> str:
        return "/v1/models"

    async def ready(self) -> bool:
        own = self._http._client is None
        http = self._http._client if self._http._client is not None else self._http._new_client()
        try:
            status, _ = await self._http._request(http, "GET", self._ready_path())
            return 200 <= status < 300
        except Exception:
            return False
        finally:
            if own:
                await http.aclose()

    async def identity(self) -> str | None:
        """The service's model name, or None when unknown."""
        return await self._http.model()

    async def close(self) -> None:
        await self._http.aclose()


class OpenAIEmbedder(HttpEmbedder):
    """Embeddings by OpenAI with the model you name."""

    def __init__(
        self,
        model: str,
        token: str,
        url: str = "",
        *,
        timeout_s: float = _TIMEOUT_S,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(url or "https://api.openai.com", token, model, timeout_s=timeout_s, client=client)

    async def embed(self, texts: Sequence[str], *, query: bool = False) -> Embedding:
        result = await super().embed(texts, query=query)
        # One name for stored vectors and identity(), whatever the reply calls the model.
        return Embedding(model=self._model, vectors=result.vectors)

    async def identity(self) -> str | None:
        return self._model

    def _payload(self, batch: list[str], query: bool) -> dict[str, Any]:
        return {"input": batch, "model": self._model}  # OpenAI refuses unknown fields such as input_type

    def _ready_path(self) -> str:
        return f"/v1/models/{quote(self._model, safe='')}"


class HttpReranker:
    """A reranking HTTP service at *url* (a LocalRouter or the like)."""

    def __init__(
        self,
        url: str,
        token: str = "",
        model: str = "",
        *,
        timeout_s: float = _TIMEOUT_S,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._http = _Http(url, token, timeout_s=timeout_s, client=client)
        self._model = model

    async def rerank(self, query: str, documents: Sequence[str], top_n: int) -> list[tuple[int, float]]:
        if not 0 < top_n <= _MAX_RERANK_DOCUMENTS:
            raise EngineFailed("top_n must be from 1 to 1000.")
        if len(documents) > _MAX_RERANK_DOCUMENTS:
            raise EngineFailed("Too many documents to rerank; send at most 1000.")
        payload: dict[str, Any] = {"query": query, "documents": list(documents), "top_n": top_n}
        if self._model:
            payload["model"] = self._model
        own = self._http._client is None
        http = self._http._client if self._http._client is not None else self._http._new_client()
        try:
            status, body = await self._http._request(http, "POST", "/v1/rerank", json=payload)
            if status in _BAD_INPUT:
                raise EngineFailed("The model service rejected that query or document.")
            if not 200 <= status < 300:
                raise EngineFailed("The model service could not rank those documents.")
            if not isinstance(body, dict):
                raise EngineFailed("The model service sent an unreadable reply.")
            results = body.get("results")
            if not isinstance(results, list):
                raise EngineFailed("The model service sent an unreadable reply.")
            ranked: list[tuple[int, float]] = []
            seen: set[int] = set()
            for entry in results:
                if not isinstance(entry, dict):
                    raise EngineFailed("The model service sent an unreadable reply.")
                index = entry.get("index")
                score = entry.get("relevance_score")
                if (
                    type(index) is not int
                    or not 0 <= index < len(documents)
                    or index in seen
                    or type(score) not in (int, float)
                    or not math.isfinite(score)
                ):
                    raise EngineFailed("The model service sent an unreadable reply.")
                seen.add(index)
                ranked.append((index, float(score)))
            if len(ranked) > top_n:
                raise EngineFailed("The model service sent an unreadable reply.")
        finally:
            if own:
                await http.aclose()
        return ranked

    async def ready(self) -> bool:
        own = self._http._client is None
        http = self._http._client if self._http._client is not None else self._http._new_client()
        try:
            status, _ = await self._http._request(http, "GET", "/v1/models")
            return 200 <= status < 300
        except Exception:
            return False
        finally:
            if own:
                await http.aclose()

    async def identity(self) -> str | None:
        """The service's model name, or None when unknown."""
        return await self._http.model()

    async def close(self) -> None:
        await self._http.aclose()
