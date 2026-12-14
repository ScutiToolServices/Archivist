"""Chunk text for Archivist: paragraphs packed into overlapping windows.

Chunks hold at most :data:`MAX_CHARS` characters and consecutive chunks share
up to :data:`OVERLAP` characters: a new chunk begins with the tail of the
previous one, so text at a boundary appears in both. A paragraph that alone
exceeds a chunk is split at sentence ends, else at spaces, else raw; the same
overlap joins its pieces. Every chunk keeps the page number of the paragraph
its new content starts on; blank chunks are dropped.
"""

from __future__ import annotations

from .models import Segment

MAX_CHARS = 1600
OVERLAP = 200

_SENTENCE_ENDS = ".!?。！？"


def chunk_segments(segments: list[Segment]) -> list[dict]:
    """Turn extracted :class:`~scuti_archivist.models.Segment` rows into chunk dicts.

    Returns ``{"text": str, "page": int | None}`` rows ready for
    :meth:`scuti_archivist.store.Store.insert_document`. No chunk exceeds
    :data:`MAX_CHARS`.
    """
    chunks: list[dict] = []
    carry = ""
    carry_page: int | None = None
    for segment in segments:
        page = segment.page
        for block in _blocks(segment.text):
            for piece in _split_block(block):
                if carry and len(carry) + 2 + len(piece) <= MAX_CHARS:
                    carry = f"{carry}\n\n{piece}"
                    continue
                if carry.strip():
                    chunks.append({"text": carry, "page": carry_page})
                # Overlap: start the new chunk with the previous chunk's tail,
                # shortened when the piece leaves no room for the full 200.
                head_len = min(OVERLAP, MAX_CHARS - 2 - len(piece)) if carry else 0
                head = carry[-head_len:] if head_len > 0 else ""
                carry = f"{head}\n\n{piece}" if head else piece
                carry_page = page
    if carry.strip():
        chunks.append({"text": carry, "page": carry_page})
    return [chunk for chunk in chunks if chunk["text"].strip()]


def _blocks(text: str) -> list[str]:
    """The paragraphs of *text*: split on blank lines and page breaks, blank ones dropped."""
    blocks: list[str] = []
    for block in text.replace("\f", "\n\n").split("\n\n"):
        block = block.strip()
        if block:
            blocks.append(block)
    return blocks


def _split_block(block: str) -> list[str]:
    """Split fresh text, reserving space for overlap in the chunk builder."""
    room = MAX_CHARS - OVERLAP - 2
    pieces: list[str] = []
    position = 0
    while len(block) - position > room:
        end = position + _cut(block[position : position + room])
        pieces.append(block[position:end])
        position = end
    if position < len(block):
        pieces.append(block[position:])
    return pieces


def _cut(window: str) -> int:
    """Where to cut *window*: past the last sentence end in its second half,
    else at the last space, else at its end. Always at least 1."""
    half = len(window) // 2
    for index in range(len(window) - 1, half, -1):
        if window[index] in _SENTENCE_ENDS:
            return index + 1
    index = window.rfind(" ", half)
    if index <= 0:
        index = window.rfind(" ")
    return index + 1 if index > 0 else len(window)
