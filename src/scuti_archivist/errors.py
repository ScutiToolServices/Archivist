"""Stable, coded failures. Messages are safe to show a user: no paths, no secrets."""

from __future__ import annotations


class ArchivistError(Exception):
    """Every failure Archivist raises on purpose; the code names the kind."""


class FileRejected(ArchivistError):
    """The uploaded file is not usable: wrong kind, unreadable, encrypted or empty."""


class NotFound(ArchivistError):
    """The collection, document or other object does not exist for this caller."""


class PermissionDenied(ArchivistError):
    """The caller may not touch that collection."""


class Conflict(ArchivistError):
    """The request collides with what is stored, such as a name already used."""


class ModelChanged(Conflict):
    """The collection's embedding model does not match what this request would use."""


class LimitExceeded(ArchivistError):
    """A limit was passed: too many documents, too much text, too many hits."""


class EngineFailed(ArchivistError):
    """A model or HTTP engine failed; the message holds no address, token or upstream text."""
