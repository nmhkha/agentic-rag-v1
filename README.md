# Vietnamese Legal Agentic RAG

[![CI](https://github.com/nmhkha/agentic-rag-v1/actions/workflows/ci.yml/badge.svg)](https://github.com/nmhkha/agentic-rag-v1/actions/workflows/ci.yml)

An end-to-end, reproducible research and production framework for retrieval and multi-hop reasoning over Vietnamese legal instruments. Specialized for complex regulatory domains, combining deterministic legal routing, domain-specific citation graph expansion, and finite-state multi-turn agentic evidence collection.

---

## 🏛️ Key Capabilities

- **Frozen Legal Corpus v2.1 (Default)**: Covers **17 normative legal instruments** (Laws, Decrees, Circulars, Decisions), comprising **945 articles** and **6,122 deterministic chunks**. Features **Vertical Overlap** (3,626 chunks enriched with leading article titles and clause context in `retrieval_text` to eliminate truncated legal references).
- **Practical Legal Router**: Zero-latency deterministic handling of exact lookups (`Điều X`, `Khoản Y Điều Z`) and legal navigation queries (`Liệt kê các điểm/khoản...`), bypassing unnecessary LLM invocations.
- **Hybrid Retrieval & Reranking**: Sparse BM25 + Dense Semantic (`jina-embeddings-v3`, L2-normalized 1024-d vectors) with candidate union reranked by `BAAI/bge-reranker-v2-m3`.
- **Domain-Specific Expansions**:
  - **Clause-Level Expansion (Mở rộng theo khoản)**: Automatically recovers sibling points ($a, b, c\dots$) to guarantee complete statutory evidence sets.
  - **Deterministic Cross-Reference Following (Nhảy dẫn chiếu)**: Automatically detects and traverses intra-document and inter-document statutory cross-references (`Điều X`, `khoản Y Điều Z`, `khoản X Điều này`, `của Luật này`).
- **Agentic Multi-Turn Loop (v1)**: LLM-driven evidence sufficiency evaluator (`Coverage Check`), dynamic missing-aspect extraction, and bounded targeted sub-query reformulation.
- **FastAPI Web Service**: High-throughput REST API with an interactive web UI client and trace auditing.

---

## 📐 System Architecture

```text
                                 [ User Query ]
                                        │
                                        ▼
                           ┌─────────────────────────┐
                           │  Practical Legal Router │
                           └────────────┬────────────┘
                                        │
            ┌───────────────────────────┴───────────────────────────┐
            ▼ (Deterministic match)                                 ▼ (Complex query)
   ┌───────────────────┐                                 ┌─────────────────────┐
   │ Exact Lookup /    │                                 │  Hybrid Retrieval   │
   │ Legal Navigation  │                                 │ (BM25 + Jina-v3)    │
   └────────┬──────────┘                                 └──────────┬──────────┘
            │                                                       │
            │                                                       ▼
            │                                            ┌─────────────────────┐
            │                                            │  BGE Reranker v2-m3 │
            │                                            └──────────┬──────────┘
            │                                                       │
            │                                                       ▼
            │                                            ┌─────────────────────┐
            │                                            │  Domain Expansions  │
            │                                            │ (Clause + Cross-Ref)│
            │                                            └──────────┬──────────┘
            │                                                       │
            │                                                       ▼
            │                                            ┌─────────────────────┐
            │                                            │ Agentic Multi-Turn  │
            │                                            │ (Coverage Check /   │
            │                                            │  Sub-query Reform)  │
            │                                            └──────────┬──────────┘
            │                                                       │
            └───────────────────────────┬───────────────────────────┘
                                        │
                                        ▼
                           ┌─────────────────────────┐
                           │ Grounded Answer with    │
                           │ Audited Legal Citations │
                           └─────────────────────────┘
```

---

## 📊 Empirical Benchmarks

All benchmark sets below are **self-annotated** against normative Vietnamese legal articles. Full provenance, corpus mappings, and source JSON paths are maintained in [`docs/RESULTS.md`](docs/RESULTS.md).

### 1. End-to-End Generation on Production `corpus-v2.1` (31 Queries / 102 Required Points)
Apples-to-apples comparison on the active 6,122-chunk index (`gemini-3.5-flash-lite`; scored via rule-based `[E#]` ID verifier + structured LLM-as-judge; `scripts/eval_generation_v21.py`):

| Metric | Standard RAG (Top-5) | Shipped Agentic RAG | Delta / Trade-off |
| :--- | :---: | :---: | :--- |
| **Required Points Covered (micro)** | 79 / 102 (77.5%) | **93 / 102 (91.2%)** | **+14 pts (+13.7 pp)** |
| **Citation Completeness (macro)** | 81.0% | **91.1%** | **+10.2 pp** *(9 wins / 0 regressions, $p=0.0039$)* |
| **Rule-Based Citation Validity** | 30 / 31 (96.8%) | **31 / 31 (100.0%)** | Zero malformed or unknown `[E#]` IDs |
| **Groundedness (LLM-judge, pooled)** | 98.0% (96 / 98) | **100.0% (117 / 117)** | Zero unsupported claims |
| **Avg Context / LLM Calls / Active LLM Time** | 5.0 chunks · 1.00 call · **2.51s** | 11.4 chunks · 3.26 calls · **6.33s** | Intentional cost–quality trade-off (+3.82s LLM time) |

### 2. Incremental Retrieval Ablation (31 In-Domain Queries, 6,122-Chunk Index)
Linear step-by-step ablation from single-retriever baseline to Vertical Overlap and structural expansion:

| Step / Configuration | Corpus | Chunk Recall | Chunk Hit Rate | Article Hit Rate | Avg Chunks |
| :--- | :---: | :---: | :---: | :---: | :---: |
| 1. **BM25 Top-5** | `corpus-v0.2` | 44.7% | 67.7% | 93.5% | 5.0 |
| 2. **Dense Top-5 (`jina-embeddings-v3`)** | `corpus-v0.2` | 48.8% | 71.0% | 90.3% | 5.0 |
| 3. **Candidate Union + BGE Reranker Top-5** | `corpus-v0.2` | 61.3% | 93.5% | 96.8% | 5.0 |
| 4. **+ Vertical Overlap (parent header injection)** | `corpus-v2.1` | **80.9%** | 96.8% | 96.8% | 5.0 |
| 5. **+ Sibling Clause Expansion** | `corpus-v2.1` | 89.4% | 96.8% | 96.8% | 8.4 |
| 6. **+ Sibling Clause & Cross-Reference Expansion** | `corpus-v2.1` | **92.7%** | **100.0%** | **100.0%** | 11.4 |

### 3. Cross-Corpus Generalization (40 Queries Across All 17 Laws)
- **Single-pass Top-5 (`corpus-v0.2` → `corpus-v2.1`):** BM25 `24.7% → 30.5%`, Dense `26.2% → 28.9%`, BGE Reranker `30.7% → 36.6%` Recall@5 (`50.0%` Hit@5, `0.3975` MRR@10).
- **Multi-turn Agentic Loop (30 new cross-corpus queries on `corpus-v0.2`):** Chunk recall improves from **22.8%** (Turn 1, 5.0 chunks) → **33.9%** (Turn 2, 6.8 chunks) → **35.6%** (Turn 3, 8.0 chunks) → **37.2%** (+ structural expansions, 16.1 chunks).

*Full benchmark ledger: [`docs/RESULTS.md`](docs/RESULTS.md) · Detailed per-study reports: [`docs/evaluation/`](docs/evaluation/).*

---

## 📁 Repository Structure

```text
├── data/
│   └── versions/corpus-v2.1/       # Default frozen legal corpus v2.1 (Vertical Overlap chunks)
├── src/legal_rag/                  # Core importable Python package
│   ├── agentic/                    # Finite-state Agentic controller
│   │   └── v1/                     # Budget-bounded multi-turn controller (Coverage check & sub-queries)
│   ├── ingestion/                  # Legal chunking & document parsers
│   ├── retrieval/                  # Sparse BM25, Dense Jina-v3, BGE Reranker
│   ├── cross_reference.py          # Deterministic legal citation & clause resolver
│   ├── practical.py                # Practical routing router
│   ├── navigation.py               # Deterministic legal structural navigation
│   ├── exact_lookup.py             # Deterministic exact provision lookup
│   └── api/                        # FastAPI application and service endpoints
├── scripts/                        # User-facing execution and evaluation CLIs
│   ├── run_agentic_rag.py          # Main CLI for Agentic RAG execution
│   ├── run_standard_rag.py         # Baseline single-pass RAG runner
│   ├── eval_legacy_31.py           # Evaluation on 31 legacy benchmark queries
│   ├── run_eval_baseline_40.py     # Evaluation on 40 cross-corpus baseline queries
│   ├── eval_agentic_multiturn_v1_30.py # Multi-turn agentic evaluation runner
│   ├── eval_generation_v21.py      # End-to-end Standard vs Agentic generation eval on corpus-v2.1
│   ├── eval_cross_reference_expansion.py # Citation expansion evaluation
│   ├── eval_clause_expansion.py    # Clause sibling expansion evaluation
│   └── build_corpus_v21.py         # Vertical Overlap corpus generator & indexer
├── eval-sets/                      # Benchmark queries & gold annotations
│   ├── retrieval/retrieval_eval.jsonl      # 31 legacy benchmark queries
│   └── retrieval/baseline_eval_40.jsonl    # 40-query cross-corpus benchmark
├── experiments/                    # Evaluation metrics, indexes, and trace runs
│   ├── indexes/corpus-v2.1/        # Precomputed Sparse (BM25) & Dense (Jina-v3) indices
│   └── retrieval/corpus-v2.1/      # Metric results JSON files (legacy_31, baseline_40)
├── docs/                           # Technical documentation and evaluation reports
│   └── evaluation/                 # Comprehensive Markdown reports
└── tests/                          # Package regression test suite
```

---

## 🚀 Installation & Environment Setup

### 1. Requirements
- Python 3.10+ (tested: 3.10.20 and 3.12.14).
- CUDA-compatible GPU recommended for accelerated reranking (CPU fallback supported).

### 2. Setup with Conda / Venv
```bash
# Clone the repository
git clone https://github.com/nmhkha/agentic-rag-v1.git
cd agentic-rag-v1

# Create and activate environment
python3 -m venv .venv
source .venv/bin/activate

# Install dependencies in editable mode
pip install -e ".[dev]"
```

### 3. LLM Configuration
Copy `.env.example` to `.env` and provide your OpenAI-compatible LLM endpoint (e.g. Gemini API, vLLM, or Ollama):
```bash
cp .env.example .env
```
Edit `.env`:
```env
RAG_LLM_PROVIDER=openai-compatible
RAG_LLM_MODEL=gemini-3.5-flash-lite
RAG_LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
RAG_LLM_API_KEY=your_api_key_here
```

---

## 💻 Quick Start & Usage

### 1. Run Agentic RAG CLI
```bash
# Execute Agentic RAG with full execution trace
python scripts/run_agentic_rag.py --query "Khi nào bên kiểm soát dữ liệu phải xóa hoặc hủy dữ liệu cá nhân?" --trace
```

### 2. Run Comprehensive Evaluation Suites
```bash
# Evaluate all 31 legacy queries (AI domain) across BM25, Dense, Rerank & Expansions
python scripts/eval_legacy_31.py

# Evaluate 40 cross-corpus baseline queries across BM25, Dense & Reranker
python scripts/run_eval_baseline_40.py

# Evaluate 3-turn Agentic Multi-turn loop on 30 cross-corpus queries
python scripts/eval_agentic_multiturn_v1_30.py

# Evaluate Clause Expansion & Cross-Reference Following
python scripts/eval_cross_reference_expansion.py
```

### 3. Launch Web API & UI
```bash
# Start FastAPI server on port 8000
python -m uvicorn legal_rag.api.app:app --host 127.0.0.1 --port 8000 --workers 1
```
Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/) in your browser to access the interactive web interface.

### 4. Run with Docker
```bash
# Build API container image (CPU PyTorch wheels by default)
docker build -t legal-agentic-rag .

# Run FastAPI service with your .env LLM configuration
docker run --rm -p 8000:8000 --env-file .env legal-agentic-rag
```

---

## 📖 Research Documentation & Reports

Detailed technical documentation and empirical findings are available in `docs/`:
- [Consolidated Benchmark Ledger (Single Source of Truth)](docs/RESULTS.md)
- [Corpus Version Registry](data/versions/README.md)
- [Legacy 31 Queries Benchmark Report](docs/evaluation/legacy_31_eval_report.md)
- [Agentic Multi-Turn Evaluation Report](docs/evaluation/agentic_multiturn_eval_report.md)
- [Cross-Reference & Citation Resolution Report](docs/evaluation/cross_reference_eval_report.md)
- [Clause-Level Expansion Report](docs/evaluation/clause_expansion_eval_report.md)
- [40-Query Baseline Evaluation Report](docs/evaluation/retrieval_baseline_eval_40_report.md)
- [Web API & Service Guide](docs/WEB_API_GUIDE.md)

---

## 🧪 Testing & CI

Run package test suites to verify ingestion, parsers, retrievers, and agentic controllers:
```bash
ruff check src tests
pytest -q
```
GitHub Actions (`.github/workflows/ci.yml`) automatically runs `ruff` linting and the offline regression test suite on every push and pull request to `main`.
