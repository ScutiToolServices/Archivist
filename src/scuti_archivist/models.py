"""Frozen result models for Archivist."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Segment:
    """One piece of extracted text and the page it came from (None for whole-file text)."""

    text: str
    page: int | None


@dataclass(frozen=True)
class Collection:
    """A collection as stored: its settings plus counts of what is inside."""

    id: str
    name: str
    owner: str
    shared: bool
    embed_model: str | None
    documents: int
    chunks: int
    created: float


@dataclass(frozen=True)
class Document:
    """A document as stored: where it came from plus its chunk count."""

    id: str
    collection_id: str
    title: str
    source: str
    chunks: int
    created: float


@dataclass(frozen=True)
class Hit:
    """One search result: a chunk of text with its score and where it lives."""

    text: str
    score: float
    document_id: str
    title: str
    collection_id: str
    collection: str
    page: int | None


@dataclass(frozen=True)
class SearchResult:
    """A search: hits best first, whether a reranker ordered them, and anything odd."""

    hits: tuple[Hit, ...]
    reranked: bool
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class Embedding:
    """An embedding reply: the model used and its dense vectors."""

    model: str
    vectors: list[list[float]]
