# Practical v1 gap-preserving evidence selection

## Existing v1 flow

The v1 controller in `src/legal_rag/agentic/v1/controller.py` retrieves the
initial query through `retrieve_evidence` in `nodes.py`, keeps its first five
reranked items in `initial_evidence`, and asks the coverage model for missing
aspects. It creates one subquery per aspect, up to the existing three-query
budget, by appending the original question to the aspect. Each retrieval call
returns its ranked `Evidence` list and writes its audit record to
`AgentState.retrieval_calls`.

Before this change, the controller flattened those lists and deduplicated them
by `chunk_id`, retaining the first item for each ID in `expansion_evidence`.
It pooled those items with initial Top-5 and reranked the pool against the
original broad query. `rerank_evidence_pool` truncated that ordering to five
immediately. A relevant result ranked highly for a targeted subquery could
therefore be displaced by broad-query results. Scores from the targeted calls
and the broad rerank are query-conditioned outputs and are not compared across
calls. Targeted reservation uses only each targeted result list's own rank.

## Policy injection and selection

`run_agentic_rag(..., final_evidence_policy=...)` is the backward-compatible
injection point. Its default is `HISTORICAL_V1`, which retains the existing
deduplication and Top-5 path. The practical router sets
`GAP_PRESERVING_V1_PRACTICAL_V1` only when the navigation, exact-lookup, and
document-scoped routes fall through to v1. With no expansion, this policy
returns the same initial Top-5 as the historical path.

With expansion, the practical controller retains each subquery's result list,
reranks the merged candidate pool once against the original question, then
selects up to five evidence items as follows:

1. Visit gaps in controller order and consider the first valid unique result
   from that targeted call (its best local rank).
2. If that chunk is already in global Top-5, the gap is satisfied without a
   reservation. The global item stays in the final selection even if new
   reservations would otherwise push it below Top-5. If it was reserved for an
   earlier gap, that same chunk satisfies both gaps and is still reserved only
   once; the next candidate is not reserved for that second gap.
3. Reserve at most two distinct expansion chunks. A third gap can still be
   covered through global ranking, but cannot consume another reservation.
4. Fill remaining positions from the complete original-query reranking in
   order, deduplicating by canonical `chunk_id`, then truncate at five.

The final `Evidence.reranker_score` comes from the original-query rerank for
both reserved and globally filled items. The targeted call contributes its
within-call rank to the trace; its score is never compared with broad-query
scores.

This preserves answer context Top-5 while making the next globally ranked
unique item available when a reservation replaces a global Top-5 item. The
selection uses retrieval work v1 already performed: no additional retrieval
or LLM call is introduced. Empty, invalid, or failed targeted calls are
recorded or skipped and leave global fill available.

## Trace fields

The run trace includes `final_evidence_policy`, `reserved_expansion_count`,
`expansion_reservations`, `expansion_gap_results`, and one
`final_evidence_selection` row for every final item. Each row has a
`selection_origin` (`INITIAL_GLOBAL`, `EXPANSION_RESERVED`, or `GLOBAL_FILL`)
and its associated `target_gap`, `sub_query`, and `target_gaps` where
applicable. Gap outcomes state whether a result was reserved, already in
global Top-5, already selected, had no valid result, or hit the reservation
cap.

## Offline fixture and manual command

`tests/agentic/v1/test_gap_preserving_selection.py` models the health-app
pattern with broad consumer/data provisions at the top of the global order,
while targeted retrieval returns Article 26(3) for health-app obligations and
Article 37(1)(c) for management and technical data-protection measures. It
uses no live API call and verifies both items survive in final Top-5.

The manual practical runner can exercise the same health-app question with
the configured local retrieval assets and configured LLM provider:

```bash
python3 scripts/manual_test_practical_router.py --query "Tôi muốn xây một app về sức khỏe cho người tiêu dùng sử dụng, tôi có cần lưu ý gì không?"
```

It prints the practical evidence policy, coverage gaps, reservations, and
final Top-5. This is a user-run smoke command; it is not part of automated
tests.
