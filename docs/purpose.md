# Purpose

**Kind:** documents and a search query → passages with their source

**Tags:** `cpu`, `mcp`, `http`

| | |
|---|---|
| Input | Text, or `.txt`, `.md`, `.html`, `.docx`, `.pdf`, `.png`, `.jpg` and `.webp` files (at most 20 MB by default), then a search query. |
| Output | Matching passages with their source and score. It writes no answers. |
| Needs | Nothing else: the built-in Harrier, Qwen3 reranker and PaddleOCR models once downloaded. Each can be a server instead; reranking and OCR can be off. |
| Runs on | Built-in embeddings and reranking were run on an NVIDIA RTX 4050; OCR runs on the CPU. CPU-only use has not been tried. |

**Use for:** document collections that agents search.
**Not for:** answering questions or chat (it holds no chat model), or keeping the original files.
