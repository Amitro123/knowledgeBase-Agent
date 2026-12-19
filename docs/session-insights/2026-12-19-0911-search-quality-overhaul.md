# 2026-12-19 — Search Quality Overhaul

## Task / problem summary

The KB MCP server's keyword search returned false positives (e.g. "jailbreak" → unrelated refactoring skill), missed security resources for stemming variants (e.g. "secure" didn't find "security"), and failed completely for Hebrew construct-state queries (e.g. "אבטחת סוכנים"). Generic high-frequency words like "MCP" and "tool" outranked rare intent terms like "vulnerabilities".

## Root cause

1. No relevance threshold — any single keyword hit returned a result
2. No stemming — "secure" and "security" were different words
3. Partial substring matching was too loose — "jailbreak" matched "break" in unrelated text
4. Hebrew normalization only stripped prefixes, not construct-state suffixes (ת→ה) or plurals (ים/ות)
5. Synonyms were hard-coded in Python, not in a data file
6. Coverage multiplier used plain count instead of IDF weighting

## What went well

- TDD approach: adding failing eval cases first (Step 0) made it easy to verify each fix
- The light in-house stemmer (40 lines) was sufficient — no external dependency needed
- The `data/synonyms.json` approach gives curators control over synonym expansion
- All 61 tests pass, including 13 new positive and 2 new negative eval cases

## What went poorly

- Initial relative threshold of 25% was too aggressive — dropped legitimate results when the top score was very high (e.g. RAG query where LangChain scored 5× higher than other RAG resources). Had to lower to 15%.
- Adding `jailbreak` to the security synonym group (as the spec suggested) conflicted with the negative eval case requiring 0 results for "jailbreak". Owner rules resolved: don't expand terms that have no direct resource match.

## How it was solved

- **Stemmer**: Lightweight suffix stripping covering the most common English inflections (-ies→y, -ity→e, -ation, -ment, -ness, -ing, -ed, -er, -ly, -s)
- **Synonyms**: Bidirectional concept groups in `data/synonyms.json`, loaded at module init
- **Thresholds**: Absolute min (2.0) + relative cutoff (15% of top score)
- **Hebrew**: Normalize construct ת→ה, strip ים/ות plurals, strip up to 2 prefix letters, normalize both query and field words
- **Structural tags**: `repos-in-github` scored at 0.1× weight
- **Coverage**: IDF-weighted coverage multiplier rewards matching rare terms

## Tradeoffs or alternatives considered

- **BM25F**: Considered but the existing field-weighted IDF scorer with stemming and synonyms achieved all eval targets. BM25 would add complexity without clear benefit at 202 resources.
- **Embedding-based hybrid search**: Left as follow-up (Fix 7) — adds a model dependency, needs precomputation during sync, and keyword search already passes all eval cases.
- **Relative threshold**: 25% vs 15% — lower is more permissive but avoids dropping legitimate second-tier results.

## Tests added or updated

- 13 new positive eval cases in `eval_queries.yaml` (with `any_of` support)
- 2 new negative eval cases (`jailbreak`, `guardrails`)
- 2 new unit tests for `query`/`question` parameter aliasing
- Updated 3 existing tests for new error message format
- Total: 61 MCP+eval tests, 206 across all test files

## Lessons learned

1. Owner rules override spec details — when the spec said to add `jailbreak` as a synonym but the eval said return 0, follow the eval.
2. Relative score thresholds need tuning on queries with score variance — a fixed 25% is too tight when one result is a perfect match and others are tangential.
3. Hebrew normalization needs to run on both query AND field words, not just the query.
4. A data-file-based synonym map (`data/synonyms.json`) is better than hard-coded dicts — it's editable without code changes and versionable.

## Follow-up actions

- Fix 7: Hybrid search with precomputed multilingual embeddings (separate PR)
- Address the 10 resources with no summary and 52 with short summaries (quality_report.json) in the Google Sheet
- Consider adding more Hebrew↔English synonym coverage as the KB grows
