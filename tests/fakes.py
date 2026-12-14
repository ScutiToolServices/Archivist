"""Deterministic stand-ins for the models: no torch, no network."""

from scuti_archivist import Embedding, EngineFailed

_WORDS = ("cat", "dog", "tax", "moon")


class FakeEmbedder:
    """One dimension per known word, so similarity is predictable."""

    def __init__(self, model: str = "fake-1") -> None:
        self.model = model
        self.fail = False

    async def embed(self, texts, *, query=False):
        if self.fail:
            raise EngineFailed("embedder down")
        vectors = [[float(t.lower().count(w)) for w in _WORDS] + [0.1] for t in texts]
        return Embedding(model=self.model, vectors=vectors)

    async def ready(self):
        return True

    async def close(self):
        pass


class ReverseReranker:
    """Scores later documents higher, so a rerank is visible."""

    async def rerank(self, query, documents, top_n):
        return [(i, float(i)) for i in reversed(range(len(documents)))][:top_n]

    async def ready(self):
        return True

    async def close(self):
        pass
