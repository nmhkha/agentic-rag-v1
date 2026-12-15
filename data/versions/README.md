# Corpus Version Registry

This file is the canonical registry of frozen corpus snapshots under `data/versions/`.
Do **not** mutate a frozen snapshot in place; create a new versioned directory with its own manifest.

| Version | Role | Scope | Status | Primary Usage |
|---|---|---|---|---|
| `corpus-v0.1` | Pilot baseline | 3 AI legal documents, 86 articles, 737 chunks | Frozen (historical) | Initial 31-query Standard RAG vs Agentic v1 end-to-end generation benchmark and historical regression tests |
| `corpus-v0.2` | Multi-document expansion | 17 Vietnamese legal documents, 945 articles, 6,122 chunks | Frozen | Cross-corpus retrieval baseline (40 queries), 30-query multi-turn retrieval study, and base articles/registry source |
| `corpus-v2.1` | Production default | Same 17 documents / 6,122 chunks + **Vertical Overlap** (3,626 child chunks enriched with parent article/clause context in `retrieval_text`) | **Active** (`src/legal_rag/paths.py`) | Runtime API/CLI (`RetrievalPipeline` default) and retrieval ablation benchmarks |

## Notes

- `corpus-v2.1/articles` and `corpus-v2.1/registry` symlink to `../corpus-v0.2/articles` and `../corpus-v0.2/registry` to avoid duplicating unchanged document metadata while keeping `chunks/chunks.jsonl` version-specific.
- Runtime default corpus path is configured in [`src/legal_rag/paths.py`](../../src/legal_rag/paths.py).
