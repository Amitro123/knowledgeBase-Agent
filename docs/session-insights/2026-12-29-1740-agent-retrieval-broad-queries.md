# Session Insight: Improving Agent Retrieval for Broad Multi-Topic Queries

**Date:** 2026-12-29

## Task / Problem Summary

A coding agent sent three broad queries to the KB MCP server (`query_kb`).
All returned 0 results with the misleading "The KB does not cover this topic"
message, despite relevant resources existing.

## Root Cause

1. **Kind-filter coverage gate bug**: `_partial_topic_weights` checked
   unknown terms against the kind-filtered subset, not the full corpus.
   Terms like "debugging" (df=4 in full KB) were flagged unknown when
   searching kind=skill (38 resources).

2. **Coverage gate strict on multi-topic queries**: 50% weighted coverage
   including unknown terms' weight is unachievable when 2+ terms are absent.

3. **Cascade corpus propagation bug**: `_run_retrieval` passed `corpus` to
   `_graph_retrieve` in entity mode but NOT to `_fused_retrieve` in cascade
   mode. Inside `_fused_retrieve_in_scope`, `_graph_retrieve` and
   `_search_resources` were called without `corpus`, losing the kind-filter
   fix for the cascade path.

## How It Was Solved

1. **Corpus propagation**: threaded `corpus` explicitly through the full
   chain: `_run_retrieval` → `_fused_retrieve` → `_fused_retrieve_in_scope`
   → `_graph_retrieve` and `_search_resources` → `_search_resources_all` →
   `_partial_topic_weights`. No global mutable state.

2. **Sub-query decomposition**: for broad queries (≥4 terms) returning 0
   results with unk_weight_ratio < 0.35, decompose into focused sub-queries
   grouped by graph concept proximity.

3. **Improved no-results message**: replaces misleading "KB does not cover
   this topic" with diagnostic showing unknown/recognized/covered terms.

4. **Partial-coverage reporting**: distinguishes terms the KB knows globally
   vs terms the returned results actually cover.

## Findings

### Hebrew-writer false positive (item 3)

Resource 77 (hebrew-writer) matches Q1's "security" through the synonym
chain: `security → injection → "voice injection" in r77's summary`. The
`data/synonyms.json` groups "injection" with security terms as a clique.
Only 1 of 242 resources (77) uses "injection" in a non-security context.

**Proposed generic fix**: dampen synonym-only concept matches where the
resource's context doesn't contain other terms from the synonym group. E.g.,
"injection" matching via the security synonym group should require at least
one other security-context word (prompt, vulnerability, exploit) in the same
resource. This is a context-aware synonym validation, not an ID-specific
exception. Not implemented in this PR to avoid changing scoring behavior.

### Q2 Cascade investigation (item 4)

Q2 returns 0 results in entity mode (unk_ratio=0.46 > 0.35, decomposition
doesn't fire). In cascade mode with the embedding model:
- Resource 137 (no-mistakes) reportedly had cosine 0.569 > DENSE_ALONE_MIN_COS (0.52)
- Since graph+BM25 return 0, the dense-alone threshold applies
- 137 should appear as a dense-only candidate in cascade mode
- Cannot verify locally (model not cached); the pytest-embeddings CI job tests this

### Kubernetes hard negative (unresolved)

Resource 252 (OpenBot) mentions kubernetes, helm, and deployment in its
content because it's an AI workspace that deploys on K8s. It matches 3 of
7 significant terms, passing the decomposition min_sig threshold. The
query returns 1 direct result instead of the expected 0. This is an
unresolved failure — the decomposition can't distinguish "query about K8s
infrastructure" from "AI tool that happens to use K8s."

## Tests Added / Modified

- Corpus propagation regression tests (4): prove `corpus=` reaches
  `_graph_retrieve`, `_search_resources`, `_run_retrieval`, `_fused_retrieve`
- Direct-result parsing regression test: proves related IDs from entity
  cards don't inflate result counts
- Decomposition ranking preservation test
- Cascade mode tests (`@pytest.mark.embeddings`)
- Held-out queries marked as provenance-unverified

## Lessons Learned

1. **Thread state explicitly, not via globals.** The `_full_corpus` global
   was fragile and missed the cascade path entirely.

2. **Test both retrieval paths.** Entity mode and cascade mode can produce
   different results; corpus propagation must work in both.

3. **Synonym cliques create transitive matches.** The injection→security
   synonym group matches non-security "voice injection". Context-aware
   synonym validation would fix this generically.

## Follow-Up Actions

- Fix the kubernetes hard negative: either raise min_sig or unk_ratio
  threshold, or add context validation to decomposition. Needs owner
  approval since it changes acceptance criteria.
- Implement context-aware synonym dampening for the injection false positive.
- Verify Q2 cascade behavior when the embedding model is available.
