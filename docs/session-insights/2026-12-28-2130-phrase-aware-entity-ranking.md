# Phrase-aware entity ranking in graph retrieve

**Date:** 2026-12-28

## Task / problem summary

Scheduled sync run 52358616790 failed the eval: query "is there a tool to
scan MCP servers for vulnerabilities" returned hexstrike-ai (248) and
VulnMCP (233) in the top-2 instead of SkillSpector (150).  hexstrike-ai
IS an MCP server that runs offensive security tools; SkillSpector SCANS
MCP skills for vulnerabilities — the right answer.

## Root cause

Two compounding issues in `_graph_retrieve`:

1. **Double curated bonus.** `_resolve_concepts` already multiplies by a 1.5×
   curated bonus in the concept confidence.  `_graph_retrieve` applied the
   same 1.5× again in `edge_weight`, giving curated concepts a 2.25× total
   boost over non-curated ones.  The curated topic "servers" (7 members)
   dominates the rare auto-tags "scan" and "vulnerabilities" (3 members each).

2. **Phrase-fragment concepts inflate entity-type matches.**  `_query_phrases`
   detects "mcp servers" as a phrase, but concept resolution still matches
   the individual concepts "servers", "mcp", "mcp-server" separately.
   Resources that ARE MCP servers collect credit from each of these
   fragment-concepts, outweighing the specific intent concepts ("scan",
   "vulnerabilities") that identify what the query actually wants.

3. **Steep coverage formula.**  `cov² × 2.5` creates a 2.4× multiplier gap
   between 100 % coverage (hexstrike mentions "MCP server") and 65 %
   (SkillSpector says "MCP agent skills", missing the exact phrase).  With
   the inflated pre-coverage score from issues 1–2, that gap decided the rank.

## What changed and why it is generic

Three targeted changes to `scripts/mcp_server.py`, all query-agnostic:

| Change | Lines | Why generic |
|--------|-------|-------------|
| Remove double curated bonus (`edge_weight = 1.0`) | concept loop in `_graph_retrieve` | Confidence already carries the curated signal; applying it twice over-weights any broad curated concept vs specific auto-tags. |
| Phrase-fragment concept penalty (`(matched/total)²`) | concept loop in `_graph_retrieve` | Whenever `_query_phrases` merges words into a phrase, concepts matching only one word of the phrase get `(1/n)²` credit.  Concepts covering the full phrase keep 1.0. |
| Piecewise coverage formula: `cov × 2.5` for cov ≥ 0.5, `cov² × 2.5` for cov < 0.5 | coverage step in `_graph_retrieve` | Resources covering at least half the query's IDF-weighted terms get a linear (gentler) multiplier; below half, the original quadratic still applies.  This prevents a small phrase-wording difference from erasing a large concept-quality lead. |

## Before / after top-5

Query: "is there a tool to scan MCP servers for vulnerabilities" (entity mode, synced data)

| Rank | Before (score) | After (score) |
|------|---------------|--------------|
| 1 | 248 hexstrike-ai (109.51) | 248 hexstrike-ai (88.70) |
| 2 | 233 VulnMCP (44.72) | **150 SkillSpector (61.68)** |
| 3 | **150 SkillSpector (40.01)** | 233 VulnMCP (52.82) |
| 4 | 232 Claude Code Templates (23.21) | 232 Claude Code Templates (25.94) |
| 5 | 105 agentmesh (20.40) | 105 agentmesh (21.78) |

## Eval counts

| Dataset | Before | After |
|---------|--------|-------|
| Synced data (run 52358616790) | 118 passed, **1 failed**, 3 skipped | **119 passed**, 0 failed, 3 skipped |
| Repo data (current main) | 119 passed, 0 failed, 3 skipped | **119 passed**, 0 failed, 3 skipped |
| Benchmark (both datasets) | 1 passed | 1 passed |

## Tradeoffs and alternatives considered

- **Partial phrase credit in `_weighted_coverage`** (giving proportional
  credit when some phrase words match): tested but abandoned because it
  boosted irrelevant resources matching the common word of a phrase (e.g.
  "team" for "red teaming"), causing a regression.
- **Global coverage exponent change** (cov^1.1 instead of cov^2): the
  feasible exponent range that satisfies both the MCP and red-teaming
  queries is only 0.01 wide — too fragile.
- **Piecewise at 0.5** was chosen because resources covering ≥ 50 % of the
  query's weighted terms are "in the ballpark" and should compete on concept
  quality, while < 50 % coverage still gets the original steep penalty.

## Lessons learned

- Curated bonuses can silently compound when applied at both the concept
  resolution and the retrieval layers.
- Phrase detection and concept resolution operate at different granularities;
  feeding phrase information into concept scoring keeps them aligned.
- A single coverage-formula parameter cannot serve all query shapes; a
  piecewise formula that changes character at a natural threshold (50 %
  IDF-weighted coverage) is more robust than tuning one global exponent.

## Tests added or updated

No test or eval files changed.  All 119 existing eval cases + 1 benchmark
continue to pass on both the synced and repo data.

## Follow-up actions

- Monitor the next scheduled sync: the fix should let it publish.
- Consider adding the phrase-member set as a return value from
  `_resolve_concepts` so concept–phrase alignment is explicit, not
  recomputed in `_graph_retrieve`.
