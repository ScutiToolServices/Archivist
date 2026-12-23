# Changelog

## Unreleased

- New admin page with a sidebar, light and dark mode and a phone layout. Library, Search, Models, Tokens and Settings are separate pages.
- Each model job is saved on its own. Uploads and reindexing go on while you use another page.

## 0.3.1

- Admin page inputs you must fill show an example. Connection fields show the expected address or model name for the chosen mode.
- The Compose stack no longer joins the `citadel_core` network.

## 0.3.0

- The passage limit per collection can be changed in Settings (1,000 to 5,000,000; default 100,000).

## 0.2.0

- Embeddings can also use OpenAI, and OCR OpenAI or Anthropic: choose the mode and a model name in Settings.

## 0.1.0

First version.

- Collections of documents with keyword and meaning search, reranked.
- TXT, Markdown, HTML, DOCX, PDF and images, with OCR for scanned pages.
- Built-in Harrier, Qwen3 and PaddleOCR, each replaceable by a server.
- HTTP API, MCP tools and an admin page with a library, settings and tokens.
- The `scuti_archivist` package and the service are released together.
