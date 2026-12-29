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

The phrase-factor calculation was extracted into a production helper
`_phrase_fragment_factor` and tested directly.  9 tests in
`TestPhraseFragmentPenalty`:

- `test_single_word_fragment_penalised` — "servers" → factor 0.25
- `test_plural_form_counts_one_position` — "server" → factor 0.25
- `test_full_phrase_no_penalty` — "mcp servers" → factor 1.0
- `test_plural_full_phrase_no_penalty` — "mcp server" → factor 1.0
- `test_vulnerability_singular_vs_plural` — both forms → factor 0.25
- `test_injection_singular_vs_plural` — both forms → factor 0.25
- `test_no_double_count_three_word_phrase` — 3-word phrase → factor ~0.11
- `test_no_overlap_returns_one` — non-overlapping concept → factor 1.0
- `test_graph_retrieve_uses_helper` — end-to-end: id=150 in top 10

3 of 9 tests FAIL with the old buggy set-intersection logic and PASS with
the fix: `test_single_word_fragment_penalised`,
`test_vulnerability_singular_vs_plural`, `test_injection_singular_vs_plural`.

## Metrics (242 resources, post-OpenBot sync)

| Mode  | Metric    | Before | After  | Δ     |
|-------|-----------|--------|--------|-------|
| BM25  | Recall@5  | 0.956  | 0.956  |  0    |
| BM25  | Hit@k     | 0.920  | 0.920  |  0    |
| BM25  | MRR@10    | 0.927  | 0.927  |  0    |
| BM25  | Abstain   | 1.000  | 1.000  |  0    |
| Graph | Recall@5  | 0.983  | 0.983  |  0    |
| Graph | Hit@k     | 1.000  | 1.000  |  0    |
| Graph | MRR@10    | 0.930  | 0.930  |  0    |
| Graph | Abstain   | 1.000  | 1.000  |  0    |

With 242 resources, graph MRR is 0.930 both before and after because the
"mcp servers" phrase is no longer detected (see threshold sensitivity below).
With 241 resources (before the OpenBot sync), graph MRR improved from
0.930 → 0.950.

## PHRASE_MIN_SHARE threshold sensitivity

The phrase "mcp servers" was detected with 241 resources but not with 242.
`_query_phrases` requires `phrase_df >= PHRASE_MIN_SHARE * min(df[a], df[b])`.

| Resources | df["servers"] | threshold (0.5 × df) | phrase_df | Detected? |
|-----------|---------------|----------------------|-----------|-----------|
| 241       | 46            | 23.0                 | 23        | Yes (23 ≥ 23.0) |
| 242       | 47            | 23.5                 | 23        | No (23 < 23.5) |

Adding one resource that mentions "servers" but not "mcp servers" tipped
df["servers"] from 46 to 47, pushing the threshold past phrase_df.  This
is a sharp cliff: half-integer boundaries make phrase detection fragile as
the corpus grows.

This is tracked as a follow-up issue (not addressed in this PR).

## Lessons learned

1. When computing coverage of a *sequence of positions*, iterate positions and
   check membership — do not intersect token/stem bags, because one position
   can contribute multiple forms to the bag.

2. Regression tests that duplicate production logic inside the test class
   instead of calling the production function do not catch bugs in the
   production code.  Extract testable helpers and call them directly.

3. `PHRASE_MIN_SHARE = 0.5` creates a sharp detection cliff at exact
   half-integer DF boundaries.  A single added resource can toggle phrase
   detection off.

## Follow-up actions

- GitHub issue for PHRASE_MIN_SHARE threshold sensitivity (sharp cliff at
  half-integer DF boundaries).
