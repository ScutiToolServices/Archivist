import pytest

from scuti_archivist import (
    Archivist,
    Conflict,
    EngineFailed,
    LimitExceeded,
    ModelChanged,
    NotFound,
    PermissionDenied,
)
from scuti_archivist.chunking import MAX_CHARS, chunk_segments
from scuti_archivist.models import Segment
from tests.fakes import FakeEmbedder, ReverseReranker


def make(tmp_path, embedder=None, reranker=None, **kwargs):
    return Archivist(
        tmp_path / "a.db", embedder=embedder or FakeEmbedder(), reranker=reranker, lens=None, **kwargs
    )


def test_chunks_stay_bounded_overlap_and_keep_pages():
    text = " ".join(f"word{i}." for i in range(1500))
    chunks = chunk_segments([Segment(text, 1), Segment("   ", 2), Segment("tail text", 3)])
    assert len(chunks) > 3
    assert all(0 < len(c["text"]) <= MAX_CHARS for c in chunks)
    assert chunks[0]["text"][-100:] in chunks[1]["text"]
    assert "word1499." in "".join(c["text"] for c in chunks)
    assert chunks[0]["page"] == 1


async def test_add_search_delete(tmp_path):
    a = make(tmp_path)
    c = await a.create_collection("u1", "notes")
    cat = await a.add_text("u1", c.id, "Cats", "the cat sat")
    await a.add_text("u1", c.id, "Money", "tax returns are due")
    found = await a.search("u1", "cat", top_k=1)
    assert found.hits[0].document_id == cat.id and found.hits[0].collection == "notes"
    listed = (await a.list_collections("u1"))[0]
    assert (listed.documents, listed.chunks, listed.embed_model) == (2, 2, "fake-1")
    await a.delete_document("u1", cat.id)
    assert all(h.document_id != cat.id for h in (await a.search("u1", "cat")).hits)


@pytest.mark.parametrize("query", ['"', "AND OR NOT", 'cat" OR *', "((", "?!"])
async def test_query_syntax_is_inert(tmp_path, query):
    a = make(tmp_path)
    c = await a.create_collection("u1", "n")
    await a.add_text("u1", c.id, "t", "the cat sat")
    await a.search("u1", query)


async def test_other_owners_are_kept_out(tmp_path):
    a = make(tmp_path)
    private = await a.create_collection("u1", "private")
    doc = await a.add_text("u1", private.id, "t", "cat secret")
    for call in (
        a.list_documents("u2", private.id),
        a.search("u2", "cat", collection_id=private.id),
        a.add_text("u2", private.id, "t", "x"),
        a.delete_collection("u2", private.id),
        a.delete_document("u2", doc.id),
        a.reindex("u2", private.id),
    ):
        with pytest.raises(NotFound):
            await call
    assert (await a.search("u2", "cat")).hits == ()

    await a.update_collection("u1", private.id, shared=True)
    assert (await a.search("u2", "cat")).hits
    for call in (
        a.add_text("u2", private.id, "t", "x"),
        a.delete_document("u2", doc.id),
        a.delete_collection("u2", private.id),
        a.update_collection("u2", private.id, shared=False),
    ):
        with pytest.raises(PermissionDenied):
            await call
    with pytest.raises(PermissionDenied):
        await a.list_collections("")  # an empty owner must never mean "operator"
    assert await a.list_collections(None)


async def test_names_are_unique_per_owner(tmp_path):
    a = make(tmp_path)
    await a.create_collection("u1", "n")
    await a.create_collection("u2", "n")
    with pytest.raises(Conflict):
        await a.create_collection("u1", "n")


async def test_model_change_needs_reindex_and_a_failed_reindex_keeps_vectors(tmp_path):
    a = make(tmp_path, FakeEmbedder("old"))
    c = await a.create_collection("u1", "n")
    await a.add_text("u1", c.id, "t", "cat")

    new = FakeEmbedder("new")
    b = make(tmp_path, new)
    with pytest.raises(ModelChanged):
        await b.add_text("u1", c.id, "t2", "dog")
    assert (await b.search("u1", "cat")).warnings  # keyword only, and says so

    new.fail = True
    with pytest.raises(EngineFailed):
        await b.reindex("u1", c.id)
    # The old model still works on the untouched data.
    assert (await a.list_collections("u1"))[0].embed_model == "old"
    assert (await a.search("u1", "meow cat")).warnings == ("Reranking is off; results are in the fused order.",)
    await a.add_text("u1", c.id, "t3", "moon")

    new.fail = False
    assert (await b.reindex("u1", c.id)).embed_model == "new"
    await b.add_text("u1", c.id, "t2", "dog")


async def test_search_reranks_and_survives_a_dead_embedder(tmp_path):
    embedder = FakeEmbedder()
    a = make(tmp_path, embedder, ReverseReranker())
    c = await a.create_collection("u1", "n")
    for i in range(3):
        await a.add_text("u1", c.id, f"t{i}", f"cat number {i}")
    result = await a.search("u1", "cat")
    assert result.reranked
    assert [h.score for h in result.hits] == sorted((h.score for h in result.hits), reverse=True)
    assert result.hits[0].score == 2.0  # the reranker's score, not the fusion score

    embedder.fail = True
    degraded = await a.search("u1", "cat")
    assert degraded.hits and degraded.warnings


async def test_limits_refuse_instead_of_truncating(tmp_path):
    a = make(tmp_path, max_document_chars=100, max_chunks=1, max_file_bytes=1000)
    c = await a.create_collection("u1", "n")
    with pytest.raises(LimitExceeded):
        await a.add_text("u1", c.id, "t", "x" * 101)
    with pytest.raises(LimitExceeded):
        await a.add_file("u1", c.id, "a.txt", b"x" * 101)
    with pytest.raises(LimitExceeded):
        await a.add_file("u1", c.id, "a.txt", b"x" * 1001)
    await a.add_text("u1", c.id, "t", "one")
    with pytest.raises(LimitExceeded):
        await a.add_text("u1", c.id, "t", "two")
    assert (await a.counts())["documents"] == 1


async def test_source_is_the_file_name_only(tmp_path):
    a = make(tmp_path)
    c = await a.create_collection("u1", "n")
    doc = await a.add_file("u1", c.id, "..\\..\\secret\\a.txt", b"cat")
    assert doc.source == "a.txt"
