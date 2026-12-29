# Fix phrase-fragment penalty double-counting

**Date:** 2026-12-29

## Task / problem summary

PR #84 (phrase-aware entity ranking) introduced a phrase-fragment penalty in
`_graph_retrieve` that reduces the contribution of concepts matching only part
of a detected query phrase.  The coverage ratio was computed as a
set-intersection size, which double-counts phrase positions when a word's token
form and stem form are both present in the intersection.

## Root cause

The penalty code built two sets per phrase:

- `_c_all  = _c_toks | _c_stms`  — concept label tokens ∪ stems
- `_pp_forms = set(_pp) | {_stem_en(w) for w in _pp}` — phrase part tokens ∪ stems

Then `n_covered = len(_c_all & _pp_forms)`.

For concept "servers" (tokens `{"servers"}`, stems `{"server"}`) against phrase
`["mcp", "servers"]` (forms `{"mcp", "servers", "server"}`), the intersection
is `{"servers", "server"}` — size 2.  The ratio becomes 2/2 = 1.0, so no
penalty is applied, even though only one phrase position (the "servers"
position) is covered.

## What went well

- The issue was straightforward to reproduce with a small script.
- The existing eval harness (benchmark_retrieval.py) made it easy to measure
  the impact before and after.
- The fix is a one-line semantic change (iterate positions, not forms).

## What went poorly

- The original code's intent was correct (count coverage), but the
  implementation conflated "matching forms" with "matched positions" — an easy
  mistake when both sets mix tokens and stems.

## How it was solved

Replaced `len(_c_all & _pp_forms)` with a position-counting loop:

```python
n_covered = sum(
    1 for part in _pp
    if part in _c_all or _stem_en(part) in _c_all
)
```

This iterates over each phrase position once, checking if the concept covers
that position (via token or stem), so a word like "servers" that matches as
both token and stem still counts as one position.

## Tradeoffs or alternatives considered

- **Alternative:** Deduplicate the intersection by mapping each form back to
  its position index.  More complex with no benefit over the simpler loop.
- **Alternative:** Remove stems from `_c_all` entirely.  This would break
  legitimate stem matches (e.g. "server" matching phrase part "servers").

## Tests added or updated

8 new tests in `TestPhraseFragmentPenalty`:
- `test_single_word_fragment_penalised` — "servers" → factor 0.25
- `test_plural_form_counts_one_position` — "server" → factor 0.25
- `test_full_phrase_no_penalty` — "mcp servers" → factor 1.0
- `test_plural_full_phrase_no_penalty` — "mcp server" → factor 1.0
- `test_vulnerability_singular_vs_plural` — both forms → factor 0.25
- `test_injection_singular_vs_plural` — both forms → factor 0.25
- `test_mcp_servers_query_ranks_scanner_first` — end-to-end ranking check
- `test_no_double_count_three_word_phrase` — 3-word phrase → factor ~0.11

## Metrics

| Mode  | Metric    | Before | After  | Δ     |
|-------|-----------|--------|--------|-------|
| BM25  | Hit@k     | 0.920  | 0.920  |  0    |
| BM25  | MRR@10    | 0.927  | 0.927  |  0    |
| BM25  | Abstain   | 1.000  | 1.000  |  0    |
| Graph | Hit@k     | 1.000  | 1.000  |  0    |
| Graph | MRR@10    | 0.930  | 0.950  | +0.02 |
| Graph | Abstain   | 1.000  | 1.000  |  0    |

Ranking changes (graph mode):
- "scan MCP servers for vulnerabilities": [250, 150] → [150, 250] (improved)
- "knowledge graph": [23, 133, 99, 187, 189] → [23, 133, 99, 131, 140] (improved)

## Lessons learned

When computing coverage of a *sequence of positions*, iterate positions and
check membership — do not intersect token/stem bags, because one position
can contribute multiple forms to the bag.

## Follow-up actions

None required.  The fix is minimal and all eval suites pass with no
regressions.
