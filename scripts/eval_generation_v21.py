#!/usr/bin/env python3
"""Evaluate Standard RAG vs. shipped Agentic RAG v1 on corpus-v2.1 (31 queries / 102 points).

Measures apples-to-apples generation quality, rule-based citation validity,
structured LLM-as-judge scores, call counts, context chunk counts, and
wall-clock latency (retrieval_ms, llm_ms, total_ms) over the active corpus-v2.1
index (6,122 chunks across 17 Vietnamese legal instruments).

Supports incremental JSONL checkpoint/resume so interrupted runs can resume
without repeating completed queries.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, median
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

# Load .env before importing runtime clients
_ENV_FILE = ROOT / ".env"
if _ENV_FILE.exists():
    for _raw in _ENV_FILE.read_text(encoding="utf-8").splitlines():
        _line = _raw.strip()
        if "=" in _line and not _line.startswith("#"):
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())

from legal_rag.agentic.v1.controller import AgenticRAGController
from legal_rag.agentic.v1.evidence_selection import GAP_PRESERVING_V1_PRACTICAL_V1
from legal_rag.cross_reference import CrossReferenceResolver
from legal_rag.evaluation.metrics import aggregate_generation
from legal_rag.generation.evidence import format_evidence
from legal_rag.generation.standard import run_rag
from legal_rag.llm_client import LLMClient, client_from_env
from legal_rag.paths import CORPUS_VERSION_DIR, INDEX_DIR
from legal_rag.retrieval.pipeline import DEFAULT_TOP_K, Evidence, RetrievalPipeline
from legal_rag.retrieval.reranker import RerankerRetriever

EVAL_SET_PATH = ROOT / "eval-sets/generation/generation_eval_v1_verified.json"
CORPUS_PATH = CORPUS_VERSION_DIR / "chunks/chunks.jsonl"
DENSE_INDEX_DIR = INDEX_DIR / CORPUS_VERSION_DIR.name / "dense"
OUTPUT_DIR = ROOT / "experiments/generation/corpus-v2.1"


class RetryingTimedLLMClient(LLMClient):
    """Wraps an LLMClient with retry/backoff and active-call timing."""

    def __init__(self, inner: LLMClient, *, max_retries: int = 8) -> None:
        self.inner = inner
        self.model = getattr(inner, "model", os.getenv("RAG_LLM_MODEL", ""))
        self.provider = getattr(inner, "provider", os.getenv("RAG_LLM_PROVIDER", "openai-compatible"))
        self.max_retries = max_retries
        self.active_llm_ms: float = 0.0
        self.call_count: int = 0

    def reset_stats(self) -> None:
        self.active_llm_ms = 0.0
        self.call_count = 0

    def generate(self, prompt: str) -> str:
        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            t0 = time.perf_counter()
            try:
                out = self.inner.generate(prompt)
                self.active_llm_ms += (time.perf_counter() - t0) * 1000.0
                self.call_count += 1
                return out
            except Exception as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    wait_s = min(60.0, 3.0 * (2 ** (attempt - 1)))
                    print(
                        f"    [LLM retry {attempt}/{self.max_retries}] {type(exc).__name__}: "
                        f"sleeping {wait_s:.0f}s...",
                        flush=True,
                    )
                    time.sleep(wait_s)
        raise RuntimeError(f"LLM failed after {self.max_retries} attempts: {last_exc}") from last_exc


class CachingTimedPipeline:
    """Deterministic cache around RetrievalPipeline with honest per-call timing.

    Standard RAG and Agentic RAG share the exact same deterministic initial
    retrieval over corpus-v2.1; caching avoids duplicate CPU reranking while
    crediting the exact measured retrieval_ms to both systems.
    """

    def __init__(self, inner: RetrievalPipeline) -> None:
        self.inner = inner
        self._cache: dict[str, tuple[list[Evidence], dict[str, Any], float]] = {}
        self.retrieval_ms: float = 0.0
        self.retrieval_calls: int = 0

    def reset_stats(self) -> None:
        self.retrieval_ms = 0.0
        self.retrieval_calls = 0

    def _get_full(self, query: str) -> tuple[list[Evidence], dict[str, Any], float]:
        key = query.strip()
        if key not in self._cache:
            t0 = time.perf_counter()
            evidences, audit = self.inner.retrieve_with_audit(
                query, DEFAULT_TOP_K, all_candidates=True
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self._cache[key] = (evidences, audit, elapsed_ms)
        return self._cache[key]

    def retrieve(
        self,
        query: str,
        top_k: int = DEFAULT_TOP_K,
        *,
        document_id: str | None = None,
    ) -> list[Evidence]:
        if document_id is not None:
            t0 = time.perf_counter()
            res = self.inner.retrieve(query, top_k, document_id=document_id)
            self.retrieval_ms += (time.perf_counter() - t0) * 1000.0
            self.retrieval_calls += 1
            return res
        evidences, _, elapsed_ms = self._get_full(query)
        self.retrieval_ms += elapsed_ms
        self.retrieval_calls += 1
        return list(evidences[:top_k])

    def retrieve_with_audit(
        self,
        query: str,
        top_k: int = DEFAULT_TOP_K,
        *,
        all_candidates: bool = False,
        document_id: str | None = None,
    ) -> tuple[list[Evidence], dict[str, Any]]:
        if document_id is not None:
            t0 = time.perf_counter()
            res, audit = self.inner.retrieve_with_audit(
                query, top_k, all_candidates=all_candidates, document_id=document_id
            )
            self.retrieval_ms += (time.perf_counter() - t0) * 1000.0
            self.retrieval_calls += 1
            return res, audit
        evidences, audit, elapsed_ms = self._get_full(query)
        self.retrieval_ms += elapsed_ms
        self.retrieval_calls += 1
        return (list(evidences) if all_candidates else list(evidences[:top_k])), dict(audit)

    def rerank_evidence_pool(
        self, query: str, pool: list[Evidence], top_k: int = DEFAULT_TOP_K
    ) -> list[Evidence]:
        t0 = time.perf_counter()
        result = self.inner.rerank_evidence_pool(query, pool, top_k)
        self.retrieval_ms += (time.perf_counter() - t0) * 1000.0
        return result


def _parse_json_object(raw: str) -> dict[str, Any]:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    return json.loads(text)


def build_judge_prompt(
    query: str,
    answer: str,
    evidences: list[Evidence],
    required_points: list[dict[str, Any]],
) -> str:
    context, _ = format_evidence(evidences)
    points_lines = [
        f"- {pt['point_id']} ({pt.get('importance', 'required')}): {pt['description']}"
        for pt in required_points
    ]
    return (
        "Bạn là giám khảo đánh giá hệ thống hỏi đáp pháp luật Việt Nam.\n"
        "Hãy đánh giá CÂU TRẢ LỜI dựa trên BẰNG CHỨNG ĐƯỢC CUNG CẤP và DANH SÁCH ĐIỂM BẮT BUỘC.\n\n"
        f"CÂU HỎI:\n{query}\n\n"
        f"BẰNG CHỨNG ĐƯỢC CUNG CẤP (có mã [E1], [E2]...):\n{context}\n\n"
        f"CÂU TRẢ LỜI CỦA HỆ THỐNG:\n{answer}\n\n"
        "DANH SÁCH ĐIỂM NỘI DUNG BẮT BUỘC:\n"
        + "\n".join(points_lines)
        + "\n\n"
        "Hãy trả về DUY NHẤT một JSON object hợp lệ với đúng các trường sau:\n"
        "{\n"
        '  "supported_point_ids": ["danh sách point_id được câu trả lời nêu đúng nội dung và có căn cứ từ bằng chứng"],\n'
        '  "citation_supported_point_ids": ["tập con của supported_point_ids mà câu trả lời có gắn [E#] trỏ đúng bằng chứng hỗ trợ điểm đó"],\n'
        '  "claim_count": <tổng số nhận định pháp lý độc lập trong câu trả lời, số nguyên >= 0>,\n'
        '  "grounded_claim_count": <số nhận định được bằng chứng hỗ trợ, <= claim_count>,\n'
        '  "unsupported_claim_count": <claim_count - grounded_claim_count>,\n'
        '  "cited_claim_count": <số nhận định có gắn [E#], <= claim_count>,\n'
        '  "correctly_cited_claim_count": <số nhận định có [E#] thực sự hỗ trợ nhận định đó, <= cited_claim_count>\n'
        "}\n"
        "Quy tắc nghiêm ngặt: chỉ đánh giá dựa trên BẰNG CHỨNG ĐƯỢC CUNG CẤP; "
        "chỉ trả về JSON thuần, không giải thích thêm."
    )


def judge_answer(
    judge_client: RetryingTimedLLMClient,
    query: str,
    answer: str,
    evidences: list[Evidence],
    required_points: list[dict[str, Any]],
) -> dict[str, Any]:
    valid_point_ids = {pt["point_id"] for pt in required_points}
    prompt = build_judge_prompt(query, answer, evidences, required_points)
    last_exc: Exception | None = None
    for _ in range(3):
        try:
            raw = judge_client.generate(prompt)
            parsed = _parse_json_object(raw)
            supported = [p for p in parsed.get("supported_point_ids", []) if p in valid_point_ids]
            cited_sup = [
                p for p in parsed.get("citation_supported_point_ids", []) if p in supported
            ]
            claims = max(0, int(parsed.get("claim_count", 0)))
            grounded = min(claims, max(0, int(parsed.get("grounded_claim_count", 0))))
            unsupported = claims - grounded
            cited = min(claims, max(0, int(parsed.get("cited_claim_count", 0))))
            correctly_cited = min(cited, max(0, int(parsed.get("correctly_cited_claim_count", 0))))
            return {
                "supported_point_ids": supported,
                "citation_supported_point_ids": cited_sup,
                "judge_claim_count": claims,
                "judge_grounded_claim_count": grounded,
                "judge_unsupported_claim_count": unsupported,
                "judge_cited_claim_count": cited,
                "judge_correctly_cited_claim_count": correctly_cited,
            }
        except Exception as exc:
            last_exc = exc
            time.sleep(1.5)
    raise RuntimeError(f"Judge parsing failed: {last_exc}") from last_exc


def load_checkpoint(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    out: dict[str, dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            out[row["query_id"]] = row
    return out


def append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def summarize_latency(records: list[dict[str, Any]]) -> dict[str, Any]:
    totals = [r["total_ms"] for r in records]
    rets = [r["retrieval_ms"] for r in records]
    llms = [r["llm_ms"] for r in records]
    sorted_totals = sorted(totals)
    p95_idx = min(len(sorted_totals) - 1, int(0.95 * len(sorted_totals)))
    return {
        "mean_total_ms": round(mean(totals), 1),
        "p50_total_ms": round(median(totals), 1),
        "p95_total_ms": round(sorted_totals[p95_idx], 1),
        "mean_retrieval_ms": round(mean(rets), 1),
        "mean_llm_ms": round(mean(llms), 1),
        "p50_llm_ms": round(median(llms), 1),
        "mean_retrieval_calls": round(mean(r["retrieval_calls"] for r in records), 3),
        "mean_llm_calls": round(mean(r["llm_calls"] for r in records), 3),
        "mean_context_chunks": round(mean(r["context_chunk_count"] for r in records), 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--limit", type=int, default=0, help="Optional limit for smoke testing")
    args = parser.parse_args()

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    std_path = OUTPUT_DIR / "standard_rag_v21.jsonl"
    ag_path = OUTPUT_DIR / "agentic_v1_v21.jsonl"
    summary_path = OUTPUT_DIR / "comparison_summary_v21.json"

    eval_payload = json.loads(EVAL_SET_PATH.read_text(encoding="utf-8"))
    items = eval_payload["items"]
    if args.limit > 0:
        items = items[: args.limit]

    std_done = load_checkpoint(std_path)
    ag_done = load_checkpoint(ag_path)
    print(
        f"Loaded {len(items)} queries ({sum(len(i['required_points']) for i in items)} required points). "
        f"Checkpoints: standard={len(std_done)}, agentic={len(ag_done)}",
        flush=True,
    )

    if len(std_done) < len(items) or len(ag_done) < len(items):
        print("Initializing corpus-v2.1 RetrievalPipeline, CrossReferenceResolver & LLM client...", flush=True)
        t0 = time.perf_counter()
        retriever = RerankerRetriever(
            corpus_path=CORPUS_PATH,
            index_dir=DENSE_INDEX_DIR,
            batch_size=args.batch_size,
        )
        base_pipeline = RetrievalPipeline(retriever=retriever)
        cached_pipeline = CachingTimedPipeline(base_pipeline)
        resolver = CrossReferenceResolver(CORPUS_PATH)
        prod_client = RetryingTimedLLMClient(client_from_env())
        judge_client = RetryingTimedLLMClient(client_from_env())
        controller = AgenticRAGController(
            cached_pipeline,
            prod_client,
            final_evidence_policy=GAP_PRESERVING_V1_PRACTICAL_V1,
            enable_structural_expansion=True,
            resolver=resolver,
        )
        print(f"Initialized in {time.perf_counter() - t0:.2f}s (model={prod_client.model})", flush=True)

        for idx, item in enumerate(items, 1):
            qid = item["query_id"]
            query = item["query"]
            req_points = item["required_points"]
            req_ids = [pt["point_id"] for pt in req_points]

            # 1. Standard RAG (Top-5)
            if qid not in std_done:
                cached_pipeline.reset_stats()
                prod_client.reset_stats()
                t_start = time.perf_counter()
                run = run_rag(query, cached_pipeline, prod_client)  # type: ignore[arg-type]
                overhead_ms = (time.perf_counter() - t_start) * 1000.0
                ret_ms = cached_pipeline.retrieval_ms
                llm_ms = prod_client.active_llm_ms
                total_ms = max(overhead_ms, ret_ms + llm_ms)
                answer = run["parsed_result"]["answer"]
                evidences = run["evidences"]
                cit_valid = bool(run["citation_validation"]["valid"])

                judged = judge_answer(judge_client, query, answer, evidences, req_points)
                record = {
                    "query_id": qid,
                    "query": query,
                    "corpus_version": CORPUS_VERSION_DIR.name,
                    "system": "standard-rag-v2.1",
                    "model": prod_client.model,
                    "answer": answer,
                    "citation_valid": cit_valid,
                    "required_point_ids": req_ids,
                    "retrieved_chunk_ids": [e.chunk_id for e in evidences],
                    "context_chunk_count": len(evidences),
                    "retrieval_calls": cached_pipeline.retrieval_calls,
                    "llm_calls": prod_client.call_count,
                    "retrieval_ms": round(ret_ms, 1),
                    "llm_ms": round(llm_ms, 1),
                    "total_ms": round(total_ms, 1),
                    "generation_error": None,
                    "evaluation_error": None,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    **judged,
                }
                append_jsonl(std_path, record)
                std_done[qid] = record
                print(
                    f"[{idx:02d}/{len(items)}] STD {qid}: "
                    f"pts={len(judged['citation_supported_point_ids'])}/{len(req_ids)}, "
                    f"cit_valid={cit_valid}, chunks={len(evidences)}, "
                    f"ret={ret_ms:.0f}ms, llm={llm_ms:.0f}ms",
                    flush=True,
                )

            # 2. Shipped Agentic RAG v1 (gap-preserving + structural expansion)
            if qid not in ag_done:
                cached_pipeline.reset_stats()
                prod_client.reset_stats()
                t_start = time.perf_counter()
                state = controller.run(query)
                overhead_ms = (time.perf_counter() - t_start) * 1000.0
                ret_ms = cached_pipeline.retrieval_ms
                llm_ms = prod_client.active_llm_ms
                total_ms = max(overhead_ms, ret_ms + llm_ms)
                answer = state.final_answer or ""
                evidences = state.current_evidence
                cit_valid = bool(state.citation_check.valid)

                judged = judge_answer(judge_client, query, answer, evidences, req_points)
                record = {
                    "query_id": qid,
                    "query": query,
                    "corpus_version": CORPUS_VERSION_DIR.name,
                    "system": "agentic-v1-v2.1",
                    "model": prod_client.model,
                    "answer": answer,
                    "final_status": state.final_status,
                    "citation_valid": cit_valid,
                    "required_point_ids": req_ids,
                    "retrieved_chunk_ids": [e.chunk_id for e in evidences],
                    "context_chunk_count": len(evidences),
                    "expansion_used": bool(state.expansion_used),
                    "structural_expansion_used": bool(state.structural_expansion_used),
                    "revision_used": bool(state.revision_used),
                    "citation_revision_used": bool(state.citation_revision_used),
                    "retrieval_calls": len(state.retrieval_calls),
                    "llm_calls": len(state.llm_calls),
                    "retrieval_ms": round(ret_ms, 1),
                    "llm_ms": round(llm_ms, 1),
                    "total_ms": round(total_ms, 1),
                    "generation_error": None,
                    "evaluation_error": None,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    **judged,
                }
                append_jsonl(ag_path, record)
                ag_done[qid] = record
                print(
                    f"[{idx:02d}/{len(items)}] AG  {qid}: "
                    f"pts={len(judged['citation_supported_point_ids'])}/{len(req_ids)}, "
                    f"cit_valid={cit_valid}, status={state.final_status}, "
                    f"chunks={len(evidences)}, llm_calls={len(state.llm_calls)}, "
                    f"ret={ret_ms:.0f}ms, llm={llm_ms:.0f}ms",
                    flush=True,
                )

    std_rows = [std_done[i["query_id"]] for i in items]
    ag_rows = [ag_done[i["query_id"]] for i in items]

    std_metrics = aggregate_generation(std_rows, benchmark_version="generation-v2.1-standard")
    ag_metrics = aggregate_generation(ag_rows, benchmark_version="generation-v2.1-agentic-v1")
    std_metrics.pop("per_query", None)
    ag_metrics.pop("per_query", None)

    summary = {
        "corpus_version": CORPUS_VERSION_DIR.name,
        "corpus_chunks": 6122,
        "eval_set": str(EVAL_SET_PATH.relative_to(ROOT)),
        "query_count": len(items),
        "model": std_rows[0]["model"] if std_rows else "",
        "hardware": "CPU (host without CUDA)",
        "standard_rag": {
            "quality": std_metrics,
            "cost_latency": summarize_latency(std_rows),
        },
        "agentic_rag_v1": {
            "quality": ag_metrics,
            "cost_latency": summarize_latency(ag_rows),
            "behavior": {
                "expansion_rate": round(mean(r["expansion_used"] for r in ag_rows), 4),
                "structural_expansion_rate": round(
                    mean(r["structural_expansion_used"] for r in ag_rows), 4
                ),
                "revision_rate": round(mean(r["revision_used"] for r in ag_rows), 4),
                "citation_revision_rate": round(
                    mean(r["citation_revision_used"] for r in ag_rows), 4
                ),
            },
        },
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("\n=== SUMMARY SAVED ===", summary_path)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
