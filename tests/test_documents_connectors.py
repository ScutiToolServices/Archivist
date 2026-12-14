import io
import json
import zipfile
from types import SimpleNamespace

import httpx
import pytest

from scuti_archivist import EngineFailed, FileRejected, HttpEmbedder, HttpReranker, LimitExceeded, extract


def pdf(*texts: str) -> bytes:
    """A minimal PDF with one line of Helvetica per page."""
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(texts)))
    objects = [
        "<</Type/Catalog/Pages 2 0 R>>",
        f"<</Type/Pages/Kids[{kids}]/Count {len(texts)}>>",
        "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    for i, text in enumerate(texts):
        stream = f"BT /F1 12 Tf 10 100 Td ({text}) Tj ET"
        objects.append(
            f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 200]/Contents {5 + 2 * i} 0 R"
            "/Resources<</Font<</F1 3 0 R>>>>>>"
        )
        objects.append(f"<</Length {len(stream)}>>\nstream\n{stream}\nendstream")
    out, offsets = "%PDF-1.4\n", []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{obj}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    out += "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    out += f"trailer\n<</Size {len(objects) + 1}/Root 1 0 R>>\nstartxref\n{xref}\n%%EOF"
    return out.encode()


class FakeLens:
    def __init__(self):
        self.asked = None

    async def read(self, data, pages=None):
        self.asked = pages
        numbers = pages or [1]
        return SimpleNamespace(
            text="", pages=[SimpleNamespace(number=n, text=f"scanned page {n}") for n in numbers]
        )


async def test_text_html_and_docx():
    assert (await extract("a.md", "﻿hello".encode(), None))[0].text == "hello"
    html = b"<html><head><title>no</title><body><script>bad()</script><p>kept</p>"
    assert (await extract("a.html", html, None))[0].text == "kept"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("word/document.xml", "<d><p><t>one</t></p><p><t>two</t></p></d>")
    assert (await extract("a.docx", buffer.getvalue(), None))[0].text == "one\n\ntwo"


async def test_pdf_ocrs_only_pages_with_little_text():
    lens = FakeLens()
    data = pdf("This page has a real text layer.", "7")
    segments = await extract("a.pdf", data, lens)
    assert lens.asked == [2]
    assert [(s.page, s.text) for s in segments] == [
        (1, "This page has a real text layer."), (2, "scanned page 2")]
    # Without OCR the short text is still kept.
    assert [s.text for s in await extract("a.pdf", data, None)][1] == "7"


@pytest.mark.parametrize("name,data", [
    ("a.exe", b"MZ"), ("noextension", b"x"), ("a.pdf", b"not a pdf"), ("a.png", b"GIF89a"),
    ("a.txt", b"\xff\xfe\xff"), ("a.txt", b"  "), ("a.docx", b"PK\x03\x04broken"),
    ("a.png", b"\x89PNG\r\n\x1a\n"),  # an image without a lens
])
async def test_bad_files_are_rejected(name, data):
    with pytest.raises(FileRejected):
        await extract(name, data, None)


async def test_too_much_text_is_refused_not_cut():
    with pytest.raises(LimitExceeded):
        await extract("a.pdf", pdf("A" * 40, "B" * 40), None, max_chars=50)
    with pytest.raises(LimitExceeded):
        await extract("a.txt", b"x" * 51, None, max_chars=50)


def client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_http_embedder_batches_and_reorders():
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append((request.headers["authorization"], body["input_type"], len(body["input"])))
        data = [{"index": i, "embedding": [float(t)]} for i, t in enumerate(body["input"])]
        return httpx.Response(200, json={"model": "m", "data": data[::-1]})

    embedder = HttpEmbedder("http://x", "tok", client=client(handler))
    result = await embedder.embed([str(i) for i in range(70)], query=True)
    assert result.model == "m" and result.vectors == [[float(i)] for i in range(70)]
    assert seen == [("Bearer tok", "query", 64), ("Bearer tok", "query", 6)]


@pytest.mark.parametrize("reply", [
    httpx.Response(500, text="secret upstream detail"),
    httpx.Response(302, headers={"location": "http://elsewhere"}),
    httpx.Response(200, text="not json"),
    httpx.Response(200, json={"data": [{"index": 5, "embedding": [1.0]}]}),
])
async def test_http_failures_say_nothing_about_the_server(reply):
    embedder = HttpEmbedder("http://hidden-host", "tok", client=client(lambda r: reply))
    with pytest.raises(EngineFailed) as error:
        await embedder.embed(["a"])
    assert "hidden-host" not in str(error.value) and "secret" not in str(error.value)


async def test_http_reranker_checks_indexes():
    def reply(results):
        return client(lambda r: httpx.Response(200, json={"results": results}))

    good = HttpReranker("http://x", client=reply([{"index": 1, "relevance_score": 0.9},
                                                 {"index": 0, "relevance_score": 0.1}]))
    assert await good.rerank("q", ["a", "b"], 2) == [(1, 0.9), (0, 0.1)]
    bad = HttpReranker("http://x", client=reply([{"index": 7, "relevance_score": 1}]))
    with pytest.raises(EngineFailed):
        await bad.rerank("q", ["a"], 1)
