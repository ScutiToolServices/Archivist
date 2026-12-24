# Planned work

Deferred work for Archivist.

## Expand Archivist with selectable RAG systems (added 2026-12-16)

- [ ] Let users choose between the **Classic RAG (SVH-RAG: Single-Vector Hybrid RAG)** and **Synapse RAG (KGMH-RAG: Knowledge Graph-Enhanced Multi-Vector Hybrid RAG)**.
  - Preserve the existing Classic RAG retrieval path and its existing collections.
  - Add semantic enrichment, multi-vector indexing, typed cross-document knowledge relationships, hybrid retrieval, bounded graph expansion, and reranking as the new system.
  - Provide a user-facing system selection and persist the choice in the database. Decide whether selection is per user, collection, or query when designing the feature.
  - Keep Archivist search-only; downstream answer generation remains the responsibility of its callers.
  - Evaluate retrieval quality, ingestion cost, and query latency against Classic RAG before making the new system a default.

**Architecture:** `.artifacts/rag-architecture-viewer.html` (all five zoomable diagrams).
