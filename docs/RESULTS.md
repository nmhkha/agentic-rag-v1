# Consolidated Benchmark Results (`RESULTS.md`)

This document is the **single source of truth** for empirical numbers cited in `README.md`, reports, and technical summaries. Every metric explicitly records its **corpus version**, **dataset size (`n`)**, **annotation provenance**, **context size**, **latency/call cost**, and **source artifact** so cross-corpus comparisons remain transparent.

---

## 1. End-to-End Generation on Production `corpus-v2.1` (Standard RAG vs. Shipped Agentic RAG)

- **Eval set:** `eval-sets/generation/generation_eval_v1_verified.json` (`n = 31` self-annotated AI-law queries, `102` required legal points; 111/111 gold supporting chunk IDs verified present in `corpus-v2.1`)
- **Corpus:** `corpus-v2.1` (**17 Vietnamese legal instruments, 945 articles, 6,122 chunks** with Vertical Overlap)
- **Model:** `gemini-3.5-flash-lite` (OpenAI-compatible endpoint); CPU-only host for local BGE reranking
- **Scoring method:** Rule-based `[E#]` citation ID/syntax verifier (`src/legal_rag/generation/verifier.py`) + structured LLM-as-judge (`gemini-3.5-flash-lite`)
- **Script & artifacts:** `scripts/eval_generation_v21.py`, `experiments/generation/corpus-v2.1/comparison_summary_v21.json`

| Metric | Standard RAG (Top-5) | Shipped Agentic RAG v1 | Delta / Trade-off |
|---|---:|---:|---|
| **Required Points Covered (micro)** | 79 / 102 (77.5%) | **93 / 102 (91.2%)** | **+14 points (+13.7 pp)** |
| **Answer / Citation Completeness (macro)** | 81.0% | **91.1%** | **+10.2 pp** |
| **Queries with 100% Point Coverage** | 18 / 31 | **24 / 31** | **9 wins / 0 regressions** (sign test $p = 0.0039$) |
| **Citation Syntax Validity (rule-based)** | 30 / 31 (96.8%) | **31 / 31 (100.0%)** | Fixed 1 malformed citation |
| **Groundedness (LLM-judge, pooled)** | 98.0% (96 / 98) | **100.0% (117 / 117)** | 0 unsupported claims |
| **Avg Context Chunks Passed to LLM** | 5.0 | 11.4 | Structural expansion fired on 90.3% of queries |
| **Avg Retrieval Calls / Query** | 1.00 | 1.23 | Targeted sub-query expansion fired on 22.6% |
| **Avg Production LLM Calls / Query** | 1.00 | 3.26 | Answer revision fired on 12.9% (hard cap: 6 calls) |
| **Active LLM Latency (mean / p50)** | **2.51s / 1.68s** | **6.33s / 6.33s** | **+3.82s (~2.5x active LLM latency)** |
| **CPU Retrieval Latency (mean / p50)** | 26.8s / 27.6s | 38.5s / 30.9s | CPU-only host (no CUDA); +11.7s mean when expansion fires |

> **Design trade-off:** Agentic RAG intentionally trades **3.26x LLM calls** (+3.82s mean active LLM latency) and expanded context (5.0 → 11.4 chunks) for **+13.7 pp micro required-point coverage** (9 improved queries, 0 regressions). Deterministic lookups (`Điều/Khoản/Điểm` & document navigation) are intercepted ahead of this loop by the zero-LLM **Practical Legal Router (<50ms)**.

---

## 2. Retrieval Ablation — 31 In-Domain AI-Law Queries (6,122-Chunk Index)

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

## 3. Cross-Corpus Single-Pass Retrieval — 40 Queries (17 Legal Instruments)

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

## 4. Agentic Multi-Turn Retrieval Loop — 30 New Cross-Corpus Queries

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

## 5. Historical Pilot Generation — `corpus-v0.1` (3 AI-Law Docs, 737 Chunks)

Preserved for historical reproducibility (`tests/evaluation/test_historical_equivalence.py`). These runs pre-dated `corpus-v2.1` Vertical Overlap and structural expansion:
- **Standard RAG Top-5 (`corpus-v0.1`):** 67.5% macro completeness (`60/102` micro), 96.1% groundedness (`experiments/reference/generation/standard-rag-v0/standard_rag_metrics_v0.json`).
- **Bottleneck finding:** Out of `102` required legal points, the initial candidate union pool (`BM25@20 ∪ Dense@20`) contained evidence for **81/102 points**, while static Top-5 truncation retained **53/102**, discarding **28 of the 81 points (34.6%)** already retrieved in the candidate pool.
- **Agentic RAG v1 (`corpus-v0.1`, without structural expansion):** 72.4% macro completeness (`65/102` micro), avg 1.23 retrieval calls and 3.48 LLM calls (`experiments/reference/generation/agentic-rag-v1/agentic_rag_metrics_v1_agentic-v1.json`).
