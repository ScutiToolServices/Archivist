"""Document text extraction: .txt, .md, .html, .htm, .docx, .pdf, and image files.

PDF parsing uses pypdfium2 under the shared ``_pdfium_lock`` from scuti_lens.
Pages without extractable text are passed to Lens for OCR when a Lens
instance is supplied. Image files require a Lens instance.
"""

from __future__ import annotations

import asyncio
import io
import threading
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from scuti_lens.core import Lens

import xml.etree.ElementTree as ET
import zipfile

from .errors import EngineFailed, FileRejected, LimitExceeded
from .models import Segment

async def _read_with_lens(lens: Lens, data: bytes, **kwargs):
    from scuti_lens.errors import FileRejected as LensFileRejected

    try:
        return await lens.read(data, **kwargs)
    except LensFileRejected as exc:
        raise FileRejected("Lens rejected the file or page selection.") from exc
    except Exception as exc:
        raise EngineFailed("Lens OCR failed.") from exc


# Shared lock with Lens to ensure pdfium thread safety
try:
    from scuti_lens.documents import _pdfium_lock  # type: ignore
except ImportError:
    _pdfium_lock = threading.Lock()

_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
_TEXT_EXTENSIONS = {".txt", ".md"}
_HTML_EXTENSIONS = {".html", ".htm"}
_DOCX_EXTENSIONS = {".docx"}
_PDF_EXTENSIONS = {".pdf"}
_MAX_PDF_PAGES = 500
_MIN_PAGE_TEXT = 16  # less than this is a scan with a stray label or page number: OCR it


def _sniff_binary(ext: str, data: bytes) -> None:
    """Validate magic bytes against binary extension; raise FileRejected on mismatch."""
    if ext == ".pdf":
        if not data.startswith(b"%PDF"):
            raise FileRejected("Invalid PDF file header.")
    elif ext == ".docx":
        if not data.startswith(b"PK\x03\x04"):
            raise FileRejected("Invalid DOCX file header.")
    elif ext == ".png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise FileRejected("Invalid PNG image header.")
    elif ext in (".jpg", ".jpeg"):
        if not data.startswith(b"\xff\xd8\xff"):
            raise FileRejected("Invalid JPEG image header.")
    elif ext == ".webp":
        if not (data.startswith(b"RIFF") and len(data) >= 12 and data[8:12] == b"WEBP"):
            raise FileRejected("Invalid WebP image header.")


# Not "head": HTML may leave it unclosed, which would hide the whole body.
_HIDDEN_TAGS = ("script", "style", "noscript", "title", "template")


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._pieces: list[str] = []
        self._ignore = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in _HIDDEN_TAGS:
            self._ignore = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in _HIDDEN_TAGS:
            self._ignore = False

    def handle_data(self, data: str) -> None:
        if not self._ignore:
            text = data.strip()
            if text:
                self._pieces.append(text)

    def get_text(self) -> str:
        return "\n".join(self._pieces)


def _extract_txt(data: bytes) -> str:
    if not data:
        raise FileRejected("The file is empty.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise FileRejected("Text files must be valid UTF-8.") from exc
    if not text.strip():
        raise FileRejected("The file is empty.")
    return text


def _extract_html(data: bytes) -> str:
    raw = _extract_txt(data)
    parser = _HTMLTextExtractor()
    try:
        parser.feed(raw)
        parser.close()
    except Exception as exc:
        raise FileRejected("Invalid HTML structure.") from exc
    text = parser.get_text().strip()
    if not text:
        raise FileRejected("The HTML document contains no readable text.")
    return text


def _extract_docx(data: bytes) -> str:
    if not data:
        raise FileRejected("The file is empty.")
    if len(data) > 50 * 1024 * 1024:
        raise FileRejected("The DOCX file exceeds size limit.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            total_size = sum(info.file_size for info in zf.infolist())
            if total_size > 100 * 1024 * 1024:
                raise FileRejected("The DOCX uncompressed size exceeds limit.")
            if "word/document.xml" not in zf.namelist():
                raise FileRejected("Invalid DOCX format: missing document.xml.")
            xml_bytes = zf.read("word/document.xml")
    except FileRejected:
        raise
    except Exception as exc:
        raise FileRejected("The DOCX file is corrupted or unreadable.") from exc

    try:
        tree = ET.fromstring(xml_bytes)
    except Exception as exc:
        raise FileRejected("Invalid XML in DOCX document.") from exc

    paragraphs: list[str] = []
    for elem in tree.iter():
        if elem.tag.endswith("}p") or elem.tag == "p":
            pieces: list[str] = []
            for child in elem.iter():
                if child.tag.endswith("}t") or child.tag == "t":
                    if child.text:
                        pieces.append(child.text)
            p_text = "".join(pieces).strip()
            if p_text:
                paragraphs.append(p_text)

    text = "\n\n".join(paragraphs).strip()
    if not text:
        raise FileRejected("The DOCX document contains no readable text.")
    return text


def _extract_pdf_pages_blocking(data: bytes, max_chars: int) -> list[tuple[int, str]]:
    if not data:
        raise FileRejected("The file is empty.")
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise EngineFailed("Install pypdfium2 to extract text from PDFs.") from exc

    with _pdfium_lock:
        try:
            with closing(pdfium.PdfDocument(data)) as doc:
                count = len(doc)
                if count <= 0:
                    raise FileRejected("The PDF has no pages.")
                if count > _MAX_PDF_PAGES:
                    raise FileRejected(f"The PDF exceeds {_MAX_PDF_PAGES} pages.")
                remaining = max_chars
                pages: list[tuple[int, str]] = []
                for idx in range(count):
                    page_num = idx + 1
                    with closing(doc[idx]) as page:
                        try:
                            tp = page.get_textpage()
                            try:
                                text = tp.get_text_range()
                            finally:
                                if hasattr(tp, "close"):
                                    tp.close()
                        except Exception:
                            text = ""
                        text = (text or "").strip()
                        pages.append((page_num, text))
                        remaining -= len(text)
                        if remaining < 0:
                            raise LimitExceeded("The document is too large.")
                return pages
        except (FileRejected, LimitExceeded):
            raise
        except Exception as exc:
            raise FileRejected("Send a readable, unprotected PDF.") from exc


async def extract(
    filename: str,
    data: bytes,
    lens: Lens | None,
    *,
    max_chars: int = 2_000_000,
) -> list[Segment]:
    """Extract text segments from *data* according to file extension in *filename*."""
    if not data:
        raise FileRejected("The file is empty.")

    ext = Path(filename).suffix.lower()
    if not ext:
        raise FileRejected("Filename has no extension.")

    known_extensions = (
        _TEXT_EXTENSIONS | _HTML_EXTENSIONS | _DOCX_EXTENSIONS | _PDF_EXTENSIONS | _IMAGE_EXTENSIONS
    )
    if ext not in known_extensions:
        raise FileRejected("Unsupported file type.")

    _sniff_binary(ext, data)

    raw_segments: list[tuple[str, int | None]] = []

    if ext in _TEXT_EXTENSIONS:
        text = await asyncio.to_thread(_extract_txt, data)
        raw_segments.append((text, None))

    elif ext in _HTML_EXTENSIONS:
        text = await asyncio.to_thread(_extract_html, data)
        raw_segments.append((text, None))

    elif ext in _DOCX_EXTENSIONS:
        text = await asyncio.to_thread(_extract_docx, data)
        raw_segments.append((text, None))

    elif ext in _IMAGE_EXTENSIONS:
        if lens is None:
            raise FileRejected("Image files require Lens for OCR.")
        reading = await _read_with_lens(lens, data)

        if not reading.pages:
            if reading.text.strip():
                raw_segments.append((reading.text.strip(), 1))
        else:
            for p in reading.pages:
                if p.text.strip():
                    raw_segments.append((p.text.strip(), p.number))

        if not raw_segments:
            raise FileRejected("OCR extracted no text from image.")

    elif ext in _PDF_EXTENSIONS:
        pages = await asyncio.to_thread(_extract_pdf_pages_blocking, data, max_chars)
        textless = [number for number, text in pages if len(text) < _MIN_PAGE_TEXT]
        ocr = {}
        if textless and lens is not None:
            reading = await _read_with_lens(lens, data, pages=textless)
            ocr = {page.number: page.text.strip() for page in reading.pages}
        for page_num, text in pages:
            if len(text) < _MIN_PAGE_TEXT:
                text = ocr.get(page_num) or text
            if text:
                raw_segments.append((text, page_num))

        if not raw_segments:
            raise FileRejected("The PDF contains no readable text.")

    # Refuse rather than truncate: silently dropped text could never be found.
    if sum(len(text) for text, _ in raw_segments) > max_chars:
        raise LimitExceeded("The document is too large.")

    return [Segment(text=text, page=page) for text, page in raw_segments]
