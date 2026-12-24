# Archivist

Stores documents in named collections and searches them for agents. It returns passages with their source; it writes no answers and holds no chat model. An installable Python package (`scuti_archivist`) and a self-hosted service around it.

| Job | Built-in model | Can be swapped for |
|---|---|---|
| Embeddings | Harrier (`microsoft/harrier-oss-v1-0.6b`) | a LocalRouter or compatible `/v1/embeddings`, or OpenAI |
| Reranking | Qwen3 (`Qwen/Qwen3-Reranker-0.6B`) | a `/v1/rerank` service, or off |
| OCR | PaddleOCR through `scuti_lens` | a LocalRouter or compatible OCR service, an OpenAI or Anthropic vision model, or off |

Files: `.txt`, `.md`, `.html`, `.docx`, `.pdf`, `.png`, `.jpg`, `.webp`. OCR runs on images and on PDF pages with almost no text.

## Retrieval systems

| Display name | Technical name | Full name | Status |
|---|---|---|---|
| Classic RAG | SVH-RAG | Single-Vector Hybrid RAG | Available |
| Synapse RAG | KGMH-RAG | Knowledge Graph-Enhanced Multi-Vector Hybrid RAG | Planned |

Classic RAG uses one embedding per passage, merges BM25 keyword and vector results with Reciprocal Rank Fusion (RRF), then optionally reranks them.

Synapse RAG is a planned selectable alternative that adds semantic enrichment, multiple vector representations and typed knowledge graph relationships. See the [feature TODO](docs/todo.md) and [architecture diagrams](.artifacts/rag-architecture-viewer.html). Archivist remains search-only; it does not generate answers.

## Run with Docker

```
docker compose up -d --build
docker compose logs archivist
```

Open `http://localhost:29407`, enter the setup code from the log and choose an admin password. Download the models (or point each job at a server), then make an access token.

More: [deployment.md](deployment.md), [admin page guide](docs/guide-web-ui.md), [changelog](CHANGELOG.md).

## Admin page

Manage collections and documents, search them, set each model job, and make access tokens. Each card is described in [the web UI guide](docs/guide-web-ui.md).

## Run on this machine

```
uv sync --extra service --extra builtin
run.bat run
```

Data, settings and models are kept in `.data/`. Forgotten password: `run.bat reset`.

## HTTP and MCP

Send `Authorization: Bearer <token>`.

| Route | Use |
|---|---|
| `GET`, `POST /api/collections` `{name, shared?}` | list, create |
| `PATCH {shared}`, `DELETE /api/collections/{id}` | share, delete |
| `GET /api/collections/{id}/documents` | list documents |
| `POST /api/collections/{id}/files?name=<file name>` | add a file; the body is the raw file |
| `POST /api/collections/{id}/texts` `{title, text}` | add text |
| `POST /api/collections/{id}/reindex` | embed again with the current model |
| `DELETE /api/documents/{id}` | delete a document |
| `POST /api/search` `{query, collection_id?, top_k?}` | returns `{hits, reranked, warnings}` |
| `/mcp` | tools `tool_archivist_list_collections`, `_search`, `_add_text`, `_list_documents`, `_delete_document` |
| `GET /health` | no token |

## Who sees what

- A collection belongs to whoever made it: a token, or a named user.
- Only its owner changes it. A shared collection can be read and searched by everyone.
- A token made with **Allow delegation** may name the user it acts for (`X-Requester-Username` header, or the MCP `requester` meta). Give this only to a trusted program such as Armory. Other tokens' names are ignored.
- Collections made on the admin page belong to `admin`. Share them for agents to search them.

## Use as a package

```python
import asyncio
from scuti_archivist import Archivist

async def main():
    archivist = Archivist("archive.db", models_dir="models")
    try:
        await archivist.download()  # once; needs the builtin extra
        notes = await archivist.create_collection("me", "notes")
        await archivist.add_text("me", notes.id, "Pets", "The cat sleeps on the mat.")
        result = await archivist.search("me", "where does the cat sleep?")
        print(result.hits[0].title, result.hits[0].text)
    finally:
        await archivist.close()

asyncio.run(main())
```

To use servers instead of the built-in models, pass `embedder=HttpEmbedder(url, token)` and `reranker=HttpReranker(url, token)` (or `reranker=None`). `OpenAIEmbedder(model, key)` embeds with OpenAI.

## Limits

- One SQLite file; vector search compares every passage. A collection holds 100,000 passages by default (admin setting `max_chunks`, up to 5,000,000); search slows by about 1 second per 100,000.
- A file is at most 20 MB (admin setting, up to 100), 500 pages and 2,000,000 characters. Larger is refused, never cut.
- A collection keeps the embedding model it was built with. After a model change it is searched by keyword only until you reindex it.
- Original files are not kept, only their text.
- The built-in models were run on Windows with an RTX 4050 (6 GB): about 2.4 GB of weights and 2.3 GB of GPU memory once embedding and reranking are loaded. OCR runs on the CPU. The Docker image (13 GB with the built-in models) was tested with the GPU on Docker Desktop. CPU-only use has not been tried.
- A question in one language about text in another can rank right but score very low, so do not cut results off by score.

## Tests

```
uv run python -m pytest tests -q
```

The tests use stand-in models.

## Documentation

- [Purpose](docs/purpose.md)
- [Deployment](deployment.md)
- [Changelog](CHANGELOG.md)
- [Docker on this PC](docs/guide-docker-same-device.md)
- [Docker on another machine](docs/guide-docker-deployment-device.md)
- [Run without Docker](docs/guide-no-docker-same-device.md)
- [Web UI](docs/guide-web-ui.md)
- [Planned work](docs/todo.md)

## License

MIT, see [LICENSE](LICENSE).
