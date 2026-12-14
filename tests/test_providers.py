"""OpenAI embeddings, and how the settings treat another provider's model and key."""

import json

import httpx

from scuti_archivist import OpenAIEmbedder
from tests.test_service import admin, client as service  # noqa: F401  (fixture)


async def test_openai_embeddings_send_only_what_openai_accepts():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"model": "m1-2026", "data": [{"index": 0, "embedding": [1.0, 0.0]}]})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    embedder = OpenAIEmbedder("m1", "k", client=http)
    result = await embedder.embed(["hi"], query=True)
    assert result.model == await embedder.identity() == "m1"
    assert str(seen[0].url) == "https://api.openai.com/v1/embeddings"
    assert json.loads(seen[0].content) == {"input": ["hi"], "model": "m1"}


def test_a_provider_needs_a_model_and_never_gets_another_apis_key(service):  # noqa: F811
    headers = admin(service)

    def put(body):
        return service.put("/admin/api/settings", json=body, headers=headers)

    assert put({"embed_mode": "openai"}).status_code == 422
    assert put({"rerank_mode": "openai"}).status_code == 422
    assert put({"embed_mode": "anthropic", "embed_model": "m"}).status_code == 422
    assert put({"embed_mode": "http", "embed_url": "http://router:1", "embed_token": "router-key"}).status_code == 200
    changed = put({"embed_mode": "openai", "embed_url": "", "embed_model": "m"}).json()
    assert changed["embed_mode"] == "openai" and changed["embed_token_set"] is False
    assert put({"ocr_mode": "anthropic", "ocr_model": "c", "ocr_token": "a-key"}).json()["ocr_token_set"] is True
    put({"ocr_mode": "builtin"})
    assert put({"ocr_mode": "anthropic"}).json()["ocr_token_set"] is True
    assert put({"ocr_mode": "openai", "ocr_model": "o"}).json()["ocr_token_set"] is False
