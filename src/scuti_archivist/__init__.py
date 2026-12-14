"""scuti_archivist: search-only RAG tool for collections, chunking, embeddings and hybrid search.

Public names: :class:`Segment`, :class:`Collection`, :class:`Document`, :class:`Hit`,
:class:`SearchResult`, :class:`Embedding`, :class:`Embedder`, :class:`Reranker`,
:class:`HarrierEmbedder`, :class:`BuiltinReranker`, :class:`HttpEmbedder`,
:class:`HttpReranker`, :func:`extract`, and :class:`Archivist` (lazy import).

Errors: :class:`ArchivistError`, :class:`FileRejected`, :class:`NotFound`,
:class:`PermissionDenied`, :class:`Conflict`, :class:`ModelChanged`, :class:`LimitExceeded`,
:class:`EngineFailed`.
"""

from __future__ import annotations

from typing import Any

from .errors import (
    ArchivistError,
    EngineFailed,
    FileRejected,
    Conflict,
    LimitExceeded,
    ModelChanged,
    NotFound,
    PermissionDenied,
)
from .models import Collection, Document, Embedding, Hit, SearchResult, Segment
from .connectors import (
    BuiltinReranker,
    Embedder,
    HarrierEmbedder,
    HttpEmbedder,
    OpenAIEmbedder,
    HttpReranker,
    Reranker,
)
from .documents import extract

__all__ = [
    # Models
    "Segment",
    "Collection",
    "Document",
    "Hit",
    "SearchResult",
    "Embedding",
    # Errors
    "ArchivistError",
    "FileRejected",
    "NotFound",
    "PermissionDenied",
    "Conflict",
    "ModelChanged",
    "LimitExceeded",
    "EngineFailed",
    # Connectors
    "Embedder",
    "Reranker",
    "HarrierEmbedder",
    "BuiltinReranker",
    "HttpEmbedder",
    "OpenAIEmbedder",
    "HttpReranker",
    # Functions
    "extract",
    # Lazy
    "Archivist",
]


def __getattr__(name: str) -> Any:
    """Lazy import for ``Archivist`` from .core, so the package imports before core.py exists."""
    if name == "Archivist":
        from .core import Archivist

        return Archivist
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")