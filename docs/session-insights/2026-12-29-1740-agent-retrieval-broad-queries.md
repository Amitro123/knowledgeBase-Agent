# Session Insight: Improving Agent Retrieval for Broad Multi-Topic Queries

**Date:** 2026-12-29

## Task / Problem Summary

A coding agent working on a Python/Vitest/Azure project sent three broad
queries to the KB MCP server (`query_kb`). All three returned 0 results
with the misleading message "The KB does not cover this topic", despite the
KB having relevant resources for each.

The queries:
1. `testing verification debugging code review security` (kind=skill)
2. `docker ci github actions testing vitest python unittest`
3. `observability telemetry cost attribution finops openrouter kql`

## Root Cause

Two compounding issues:

1. **Kind-filter coverage gate bug**: When `kind=skill` filtered resources
   to 38 items, terms like "debugging" (df=4 in full KB) and "verification"
   (df=2) were treated as "unknown topics" because they were absent from the
   skill-only subset. The coverage gate then rejected everything.

2. **Coverage gate strict on multi-topic queries**: For 6-8 term queries
   where 1-2 terms are truly absent from the KB (vitest, unittest,
   attribution), the coverage gate requires 50% weighted coverage including
   the unknown terms' weight, which no single resource achieves.

3. **Misleading error message**: "The KB does not cover this topic" was
   factually wrong for queries #1 and #3, where the KB has strong coverage
   of the main topics (security, testing, observability).

## What Went Well

- Focused queries like "mutation testing", "TDD skills", "local telemetry
  viewer" each ranked the expected resource #1, confirming the core ranking
  is good — the problem is only in the broad-query handling.
- The existing eval suite (120 tests) provided strong guardrails against
  regressions during the fix.
- Proper regex-based result extraction (`^- \*\*id=(\d+)\*\*`) vs. the
  naive `**id=` scan avoids counting related-resource IDs from entity cards.

## What Went Poorly

- Initial `_query_kb_ids` parser counted `**id=` from related-resource
  sections in entity cards, inflating direct result counts. Independent
  review caught this critical bug.
- Initial attempt to relax the coverage gate globally (known-term-only gate)
  broke negative cases: off-topic queries like "kubernetes helm chart" started
  returning AI resources because terms like "deployment" and "scaling" exist
  incidentally in AI resources.
- The request-global `_full_corpus` mutable variable was fragile; replaced
  with explicit `corpus` parameter threading.

## How It Was Solved

Three changes:

1. **Kind-filter fix**: `_partial_topic_weights` accepts a `corpus`
   parameter. `_graph_retrieve` accepts `corpus` and passes it through.
   When a kind filter is active, the coverage gate checks unknown
   terms against the **full** resource list.

2. **Sub-query decomposition**: When a broad query (4+ terms) returns 0
   results and the unknown-weight ratio is low (<35%), the query is
   automatically decomposed into focused sub-queries grouped by graph
   concept proximity. Results are ranked by significant-term coverage
   and that ranking is preserved through to the output.

3. **Improved no-results message**: Replaces "The KB does not cover this
   topic" with diagnostic output distinguishing unknown terms (not in any
   KB resource), recognized-but-uncovered terms (in KB but not in results),
   and covered terms.

4. **Partial-coverage reporting**: When results exist but don't cover all
   query terms, the message distinguishes globally-recognized terms from
   those actually covered by the returned results.

## Tradeoffs and Alternatives Considered

- **Globally lowering the coverage threshold** was rejected (user requirement).
- **Known-term-only coverage gate** was tried but reverted: it let through
  off-topic results for queries with incidentally shared vocabulary.
- **Decomposition for all low-coverage results** was tried but too aggressive.
- **Request-global `_full_corpus`** was replaced with explicit `corpus`
  parameter per reviewer feedback.

## Tests Added

- `scripts/eval_agent_queries.yaml` — New evaluation suite with:
  - 3 agent positive cases (kind-filter fix, broad queries)
  - 1 agent no-results case with diagnostic message check
  - 1 decompose-positive case (observability query)
  - 6 agent negative cases (including kubernetes hard negative)
  - 4 held-out positive cases + 3 held-out negative cases
  - Cascade-mode variants (pytest-embeddings marker)
- `scripts/test_eval_agent_queries.py` — Test runner with:
  - Proper `_direct_result_ids` regex extraction (excludes related IDs)
  - Regression test proving related IDs don't count as direct results
  - Decomposition ranking preservation test
  - Cascade mode tests (embeddings marker)

## Lessons Learned

1. **Parse output structure carefully.** `**id=` appears in both direct
   results and entity-card related sections. Only unindented `- **id=`
   lines at column 0 are direct results.

2. **Avoid request-scoped global state.** `_full_corpus` as a module-level
   variable is fragile. Pass `corpus` explicitly through the call chain.

3. **Test negatives against the latest synced data.** The kubernetes query
   found resource 252 (OpenBot) on CI because the data was newer than
   local. Negative cases must be robust to data additions.

4. **Broad multi-topic queries need decomposition, not threshold relaxation.**
   Lowering the coverage gate globally lets off-topic queries through.
   Decomposition targets only the cases where the gate is too strict.

## Follow-Up Actions

- PR #85 (phrase double-count fix) is not merged yet. This PR works on
  main. Rebase after #85 merges and rerun evaluations.
- Q2 (testing tools) still returns 0 results in entity mode. The original
  report mentioned no-mistakes (137) through semantic retrieval. Need to
  verify cascade mode behavior when embeddings are available.
