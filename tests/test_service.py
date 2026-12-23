import json
import re

import pytest
from starlette.testclient import TestClient

from scuti_archivist.service.app import App, create_app
from scuti_archivist.service.store import SettingsStore
from tests.fakes import FakeEmbedder

PASSWORD = "correct horse battery"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(App, "_embedder_of", lambda self, settings: FakeEmbedder())
    monkeypatch.setattr(App, "_reranker_of", lambda self, settings: None)
    monkeypatch.setattr(App, "_ocr_of", lambda self, settings: (None, None))
    store = SettingsStore(tmp_path)
    with TestClient(create_app(store, tmp_path)) as test_client:
        test_client.store = store
        yield test_client


def admin(client):
    code = client.store.setup_code()
    assert client.post("/admin/api/setup", json={"code": code, "password": PASSWORD}).status_code == 200
    return {"X-Admin-Password": PASSWORD}


def token(client, headers, name, delegate=False):
    made = client.post("/admin/api/tokens", json={"name": name, "delegate": delegate}, headers=headers)
    return {"Authorization": f"Bearer {made.json()['token']}"}


def test_first_run_and_auth(client):
    assert client.get("/health").json() == {"status": "ok", "ready": True}
    assert client.get("/admin/api/state").json() == {"needs_setup": True}
    assert client.post("/admin/api/setup", json={"code": "no", "password": PASSWORD}).status_code == 401
    headers = admin(client)
    assert client.post("/admin/api/setup", json={"code": "x", "password": PASSWORD}).status_code == 409
    assert client.get("/admin/api/settings").status_code == 401
    assert client.get("/admin/api/settings", headers=headers).status_code == 200
    assert client.get("/api/collections").status_code == 401
    assert client.post("/mcp", json={}).status_code == 401


def test_pages_and_no_path_traversal(client):
    for path in ("/", "/admin"):
        page = client.get(path).text
        assert "<title>Archivist" in page
        # The page only names files that web/ holds: a stale build would show a blank page.
        files = re.findall(r'(?:src|href)="\./([^"]+)"', page)
        assert files and all(client.get(f"/{name}").status_code == 200 for name in files)
    for path in ("/%2e%2e/pyproject.toml", "/admin/%2e%2e%2fpyproject.toml", "/..%2f..%2fVERSION"):
        assert client.get(path).status_code == 404


def test_only_delegate_tokens_act_for_users(client):
    headers = admin(client)
    plain, delegate = token(client, headers, "plain"), token(client, headers, "armory", True)
    as_alice = {"X-Requester-Username": "alice"}
    made = client.post("/api/collections", json={"name": "a"}, headers=delegate | as_alice).json()
    assert made["owner"] == "user:alice"
    spoof = client.get("/api/collections", headers=plain | as_alice).json()
    assert spoof == {"collections": []}
    url = f"/api/collections/{made['id']}/documents"
    assert client.get(url, headers=plain | as_alice).status_code == 404
    assert client.get(url, headers=delegate | {"X-Requester-Username": "bob"}).status_code == 404
    assert client.get(url, headers=delegate | as_alice).status_code == 200


def test_library_over_http(client):
    headers = admin(client)
    auth = token(client, headers, "t")
    cid = client.post("/api/collections", json={"name": "n"}, headers=auth).json()["id"]
    base = f"/api/collections/{cid}"
    doc = client.post(f"{base}/files?name=a.txt", content=b"the cat sat", headers=auth).json()
    assert doc["source"] == "a.txt"
    assert client.post(f"{base}/texts", json={"title": "t", "text": "dog"}, headers=auth).status_code == 200
    hits = client.post("/api/search", json={"query": "cat", "top_k": 1}, headers=auth).json()["hits"]
    assert hits[0]["document_id"] == doc["id"]
    assert client.post(f"{base}/reindex", headers=auth).status_code == 200
    assert client.post(f"{base}/files?name=a.exe", content=b"MZ", headers=auth).status_code == 415
    assert client.post("/api/collections", json={"name": "n"}, headers=auth).status_code == 409
    assert client.delete(f"/api/documents/{doc['id']}", headers=auth).status_code == 200
    assert client.delete(base, headers=auth).status_code == 200

    # The operator library: same routes, sees everything, owns what it creates.
    lib = "/admin/api/library"
    made = client.post(f"{lib}/collections", json={"name": "ops"}, headers=headers).json()
    assert made["owner"] == "admin"
    assert client.get(f"{lib}/collections/{made['id']}/documents", headers=headers).json() == {"documents": []}
    assert client.post(f"{lib}/search", json={"query": "cat"}, headers=headers).status_code == 200
    assert client.get(f"{lib}/collections").status_code == 401


def test_upload_size_limit(client):
    headers = admin(client)
    auth = token(client, headers, "t")
    assert client.put("/admin/api/settings", json={"max_file_mb": 1}, headers=headers).status_code == 200
    cid = client.post("/api/collections", json={"name": "n"}, headers=auth).json()["id"]
    reply = client.post(f"/api/collections/{cid}/files?name=a.txt", content=b"x" * (1024 * 1024 + 1), headers=auth)
    assert reply.status_code == 413


def test_settings_keep_tokens_secret(client, tmp_path):
    headers = admin(client)
    body = {"embed_mode": "http", "embed_url": "http://localhost:1", "embed_token": "s3cret-value"}
    reply = client.put("/admin/api/settings", json=body, headers=headers)
    assert reply.json()["embed_token_set"] is True and "s3cret-value" not in reply.text
    assert b"s3cret-value" not in (tmp_path / "archivist.db").read_bytes()
    assert client.store.archivist_settings().embed_token == "s3cret-value"
    client.put("/admin/api/settings", json={"max_file_mb": 5}, headers=headers)
    assert client.store.archivist_settings().embed_token == "s3cret-value"
    client.put("/admin/api/settings", json={"embed_token": ""}, headers=headers)
    assert client.store.archivist_settings().embed_token == ""
    for bad in ({"embed_url": "file:///etc"}, {"embed_mode": "x"}, {"max_file_mb": 0}):
        assert client.put("/admin/api/settings", json=bad, headers=headers).status_code == 422


def test_revoked_token_stops_working(client):
    headers = admin(client)
    auth = token(client, headers, "t")
    token_id = client.get("/admin/api/tokens", headers=headers).json()["tokens"][0]["id"]
    client.delete(f"/admin/api/tokens/{token_id}", headers=headers)
    assert client.get("/api/collections", headers=auth).status_code == 401


def rpc(client, auth, method, params=None):
    reply = client.post(
        "/mcp", headers=auth | {"Accept": "application/json, text/event-stream"},
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
    )
    assert reply.status_code == 200, reply.text
    data = [line[5:] for line in reply.text.splitlines() if line.startswith("data:")]
    return json.loads(data[-1] if data else reply.text)["result"]


def test_mcp_tools_act_as_the_requester(client):
    headers = admin(client)
    plain, delegate = token(client, headers, "plain"), token(client, headers, "armory", True)
    made = client.post("/api/collections", json={"name": "a"},
                       headers=delegate | {"X-Requester-Username": "alice"}).json()
    names = {t["name"] for t in rpc(client, plain, "tools/list")["tools"]}
    assert names == {f"tool_archivist_{n}" for n in
                     ("list_collections", "search", "add_text", "list_documents", "delete_document")}

    def call(auth, name, arguments):
        return rpc(client, auth, "tools/call", {
            "name": name, "arguments": arguments, "_meta": {"requester": {"username": "alice"}}})

    args = {"collection_id": made["id"], "title": "t", "text": "cat"}
    assert call(plain, "tool_archivist_add_text", args)["isError"]
    assert not call(delegate, "tool_archivist_add_text", args).get("isError")
    found = call(delegate, "tool_archivist_search", {"query": "cat"})
    assert "cat" in found["content"][0]["text"]


def test_max_chunks_setting(client):
    headers = admin(client)
    auth = token(client, headers, "t")
    save = lambda value: client.put("/admin/api/settings", json={"max_chunks": value}, headers=headers)
    for bad in (999, 5_000_001, "2000", True, 1000.5):
        assert save(bad).status_code == 422
    assert save(1000).json()["max_chunks"] == 1000
    cid = client.post("/api/collections", json={"name": "n"}, headers=auth).json()["id"]
    body = {"title": "big", "text": "word " * 300_000}  # over 1,000 passages
    add = lambda: client.post(f"/api/collections/{cid}/texts", json=body, headers=auth)
    assert add().status_code == 413
    assert save(5000).status_code == 200  # applies without a restart
    assert add().status_code == 200
    for stored, read in (("10", 1000), ("9999999", 5_000_000), ("abc", 100_000)):
        client.store.save_settings(max_chunks=stored)
        assert client.store.archivist_settings().max_chunks == read
