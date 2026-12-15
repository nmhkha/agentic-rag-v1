# Consolidated Benchmark Results (`RESULTS.md`)

This document is the **single source of truth** for empirical numbers cited in `README.md`, reports, and technical summaries. Every metric explicitly records its **corpus version**, **dataset size (`n`)**, **annotation provenance**, **context size**, and **source artifact** so cross-corpus comparisons remain transparent.

---

## 1. Retrieval Ablation — 31 In-Domain AI-Law Queries (6,122-Chunk Index)

- **Eval set:** `eval-sets/retrieval/retrieval_eval.jsonl` (`n = 31`, self-annotated against normative legal articles)
- **Search space:** All 6,122 chunks across 17 Vietnamese legal instruments
- **Source artifacts:**
  - `experiments/retrieval/corpus-v0.2/legacy_31_eval_results.json`
  - `experiments/retrieval/corpus-v2.1/legacy_31_eval_results.json`

| Step / Configuration | Corpus | Chunk Recall | Chunk Hit Rate | Article Hit Rate | Avg Chunks |
|---|---|---:|---:|---:|---:|
| 1. BM25 Top-5 | `corpus-v0.2` | 44.7% | 67.7% | 93.5% | 5.0 |
| 2. Dense Top-5 (`jina-embeddings-v3`) | `corpus-v0.2` | 48.8% | 71.0% | 90.3% | 5.0 |
| 3. Candidate Union + BGE Reranker Top-5 | `corpus-v0.2` | 61.3% | 93.5% | 96.8% | 5.0 |
| 4. + Vertical Overlap (parent header injection) | `corpus-v2.1` | **80.9%** | 96.8% | 96.8% | 5.0 |
| 5. + Sibling Clause Expansion | `corpus-v2.1` | 89.4% | 96.8% | 96.8% | 8.4 |
| 6. + Sibling Clause & Cross-Reference Expansion | `corpus-v2.1` | **92.7%** | **100.0%** | **100.0%** | 11.4 |

> **Note:** Steps 5–6 expand the retrieved set deterministically beyond Top-5; recall gains should always be read alongside average chunk count (`8.4` and `11.4` chunks).

---

## 2. Cross-Corpus Single-Pass Retrieval — 40 Queries (17 Legal Instruments)

- **Eval set:** `eval-sets/retrieval/baseline_eval_40.jsonl` (`n = 40`: 10 verified AI-law queries + 30 newly designed self-annotated queries across all 17 documents)
- **Source artifacts:**
  - `experiments/retrieval/corpus-v0.2/baseline_40_eval_results.json`
  - `experiments/retrieval/corpus-v2.1/baseline_40_eval_results.json`

| Retriever (Top-5) | `corpus-v0.2` Recall@5 | `corpus-v2.1` Recall@5 | `corpus-v2.1` Hit@5 | `corpus-v2.1` MRR@10 |
|---|---:|---:|---:|---:|
| BM25 Sparse | 24.7% | **30.5%** | 45.0% | 0.3275 |
| Dense (`jina-embeddings-v3`) | 26.2% | **28.9%** | 40.0% | 0.3158 |
| Candidate Union + BGE Reranker | 30.7% | **36.6%** | **50.0%** | **0.3975** |

---

## 3. Agentic Multi-Turn Retrieval Loop — 30 New Cross-Corpus Queries

- **Eval set:** 30 new cross-corpus queries from `baseline_eval_40.jsonl` spanning 17 laws (`n = 30`, self-annotated)
- **Corpus:** `corpus-v0.2` (6,122 chunks)
- **Script / Source artifact:** `scripts/eval_agentic_multiturn_v1_30.py`, `experiments/retrieval/corpus-v0.2/agentic_v1_multiturn_30_results.json`

| Stage / Turn | Chunk Recall | Chunk Hit Rate | Article Hit Rate | Avg Chunks |
|---|---:|---:|---:|---:|
| Turn 1 — Single-Pass Top-5 | 22.8% | 30.0% | 43.3% | 5.0 |
| Turn 2 — Agentic Hop 1 (Gap Expansion) | 33.9% | 40.0% | 46.7% | 6.8 |
| Turn 3 — Agentic Hop 2 (Deep Loop) | 35.6% | 40.0% | 46.7% | 8.0 |
| Turn 3 + Deterministic Expansions (Clause + Cross-Ref) | **37.2%** | 40.0% | 46.7% | 16.1 |

---

## 4. End-to-End Generation — Standard RAG vs. Agentic RAG v1 (Historical Pilot)

- **Eval set:** `eval-sets/generation/generation_eval_v1_verified.json` (`n = 31` queries, `102` required legal points, self-annotated)
- **Corpus:** `corpus-v0.1` (3 AI-law documents, 737 chunks) — *historical generation benchmark; separate from the `corpus-v0.2`/`corpus-v2.1` retrieval benchmarks above*
- **Scoring method:** Rule-based `[E#]` citation ID/syntax verifier (`src/legal_rag/generation/verifier.py`) + structured LLM-as-judge (`gemini-3.5-flash-lite`)
- **Source artifacts:**
  - `experiments/reference/generation/standard-rag-v0/standard_rag_metrics_v0.json`
  - `experiments/reference/generation/agentic-rag-v1/agentic_rag_metrics_v1_agentic-v1.json`

| Metric | Standard RAG (Top-5) | Agentic RAG v1 | Notes |
|---|---:|---:|---|
| Citation / Answer Completeness (macro) | 67.5% | **72.4%** | +4.8 pp on `n = 31` (small-sample pilot) |
| Citation Correctness (LLM-judge) | 96.1% | **98.3%** | Rule-based syntax validity: 30/31 in baseline |
| Groundedness (LLM-judge) | 96.1% | 96.7% | Within small-sample variance |
| Unsupported Claim Rate (LLM-judge) | 3.87% | 3.33% | Within small-sample variance |
| Avg Retrieval Calls / Query | 1.00 | 1.23 | Expansion triggered on 19.4% of queries |
| Avg Production LLM Calls / Query | 1.00 | 3.48 | Intentional cost–quality trade-off (hard cap: 6 calls) |

### Bottleneck Analysis (Standard RAG Candidate Coverage)
- Out of `102` required legal points across the 31 queries, the initial candidate union pool (`BM25@20 ∪ Dense@20`) contained evidence for **81/102 points**.
- Static Top-5 truncation retained **53/102 points**, discarding **28 of the 81 points (34.6%)** already retrieved in the candidate pool.
