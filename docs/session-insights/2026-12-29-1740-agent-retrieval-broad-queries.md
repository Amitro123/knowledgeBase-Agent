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

Three compounding issues:

1. **Kind-filter coverage gate bug**: When `kind=skill` filtered resources
   to 38 items, terms like "debugging" (which exist in the full 241-resource
   KB) were treated as "unknown topics" because they were absent from the
   skill-only subset. The coverage gate then rejected everything.

2. **Coverage gate too strict for multi-topic queries**: The gate requires
   each result to cover ≥50% of the query's IDF-weighted terms. For 6-8
   term queries, no single resource covers enough terms, so everything is
   rejected — even when individual terms do match resources.

3. **Misleading error message**: "The KB does not cover this topic" was
   factually wrong for queries #1 and #3, where the KB has strong coverage
   of the main topics (security, testing, observability).

## What Went Well

- Focused queries like "mutation testing", "TDD skills", "local telemetry
  viewer" each ranked the expected resource #1, confirming the core ranking
  is good — the problem is only in the broad-query handling.
- The existing eval suite (120 tests) provided strong guardrails against
  regressions during the fix.

## What Went Poorly

- Initial attempts at a "known-term-only" relaxed coverage gate broke
  negative cases: off-topic queries like "kubernetes helm chart deployment"
  started returning AI resources because terms like "deployment" and
  "scaling" exist incidentally in AI resources.
- Sub-query decomposition needed several iterations of safeguards (minimum
  significant-term hits, unknown-weight-ratio threshold) to avoid false
  positives on off-topic queries.

## How It Was Solved

Three changes:

1. **Kind-filter fix**: `_partial_topic_weights` now accepts a `corpus`
   parameter. When a kind filter is active, the coverage gate checks unknown
   terms against the **full** resource list, not the filtered subset.

2. **Sub-query decomposition**: When a broad query (4+ terms) returns 0
   results and the unknown-weight ratio is low (<35%), the query is
   automatically decomposed into focused sub-queries grouped by graph
   concept proximity. Results are ranked by how many significant (non-common)
   original terms each resource covers.

3. **Improved no-results message**: Replaces "The KB does not cover this
   topic" with diagnostic output showing unrecognized terms, active filters,
   and suggested focused retry queries.

Supporting changes: improved `query_kb` tool description with agent best
practices, SKILL.md query guidance, and a new evaluation suite.

## Tradeoffs and Alternatives Considered

- **Globally lowering the coverage threshold** was rejected (user requirement).
- **Known-term-only coverage gate** was tried but reverted because it let
  through off-topic results for queries with incidentally shared vocabulary.
- **Decomposition for all low-coverage results** (not just 0-result queries)
  was tried but was too aggressive for negative cases.
- **The conservative decomposition** (only for 0-result queries with low
  unknown-weight ratio) was chosen as the safest approach that still fixes
  the most impactful case (Q3: observability).

## Tests Added

- `scripts/eval_agent_queries.yaml` — New evaluation suite with:
  - 3 agent positive cases (kind-filter fix, broad queries)
  - 1 agent no-results case with diagnostic message check
  - 1 decompose-positive case (observability query)
  - 5 agent negative cases (off-topic queries must abstain)
  - 4 held-out positive cases + 3 held-out negative cases
- `scripts/test_eval_agent_queries.py` — Test runner for the new suite

All 120 existing tests remain green. 6 new tests added.

## Lessons Learned

1. **Broad multi-topic queries are fundamentally different from focused
   queries.** The coverage gate is correct for focused queries ("weather
   forecast") but too strict for agent-style broad surveys. The fix needs
   to distinguish these patterns without lowering the gate globally.

2. **Vocabulary overlap between domains is a hard problem.** Terms like
   "deployment", "scaling", "app" exist in both AI resources and
   non-AI contexts. Simple keyword-based approaches (relaxed gates,
   decomposition) can't distinguish intent without semantic understanding.

3. **Sub-query decomposition needs aggressive quality gates.** Without the
   significant-term filter and unknown-weight-ratio guard, decomposition
   turns off-topic queries into false positives.

4. **Improving the message is as important as improving the ranking.** Even
   when the coverage gate correctly rejects results, the old message
   ("KB does not cover this topic") gave agents wrong conclusions. The new
   diagnostic message helps agents retry with better queries.

## Follow-Up Actions

- A parallel PR fixing phrase-position double counting in scoring is in
  progress. The two changes touch overlapping code in `_graph_retrieve`
  and `_search_resources_all`. Expect merge conflicts in the coverage gate
  sections.
- Consider adding synonym expansion for common agent terms (e.g. "testing"
  → "evaluation", "quality assurance") to improve coverage of broad queries.
- Monitor the query log for broad queries that still return 0 results after
  this change.
