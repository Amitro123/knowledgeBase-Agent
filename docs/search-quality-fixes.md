# Search quality fixes for the KB MCP server

> **Historical.** This plan was worked through in December 2026, starting with
> #42. It describes the code at commit `f422ddc`; for how search works today see
> the README ("Entity-first graph retrieval" and "Cascade search").

**Goal:** make `query_kb` reliable for AI agents. Agents ask natural-language
questions (English or Hebrew) and act on whatever comes back. They can't tell
a weak match from a real one, so a wrong top result does more harm than an
empty one.

**Main file:** `scripts/mcp_server.py` (`_search_resources`, `_expand_keywords`,
`_SYNONYMS`, `_field_match_quality`, `query_kb`, `search_tags`).
**Tests:** `scripts/test_mcp_server.py`, `scripts/test_eval_queries.py`,
`scripts/eval_queries.yaml`.

All 59 MCP and eval tests pass today. They pass because every eval query
matches tag text word for word ("prompt injection", "skill security"). The
failures below were reproduced at commit `f422ddc` (202 resources).

---

## Step 0: add failing eval cases first (TDD)

Add these to `scripts/eval_queries.yaml` before changing any ranking code, and
confirm they fail. Every later step should turn some of them green without
breaking the existing cases.

```yaml
positive:
  - query: "is there a tool to scan MCP servers for vulnerabilities"
    expected_ids: [150]          # NVIDIA / SkillSpector
    k: 3
    comment: "rare term 'vulnerabilities' must beat generic 'MCP'/'tool'"

  - query: "how do I protect my agent from prompt injection"
    expected_ids: [150]
    k: 3

  - query: "secure"
    expected_ids: [168, 169, 172]   # any of these in top-5 (security-tagged)
    k: 5
    comment: "stemming: secure -> security"

  - query: "אבטחת סוכנים"
    expected_ids: [150, 168, 169, 170, 171, 172, 173]
    k: 5
    comment: "Hebrew construct form אבטחת must map to security"

  - query: "sandbox for running untrusted agent code"
    expected_ids: [171]
    k: 3

negative:
  - query: "jailbreak"      # today returns id=161 (refactoring skill) at score 1.0
  - query: "guardrails"     # correctly empty today; keep it that way unless a guardrails resource is added
```

If the runner checks "all expected ids in top-k", add support for an
`any_of: true` flag, which the `secure` and Hebrew cases need.

Also add 5–10 more natural-language queries that you write yourself, each
with an expected id you have checked by hand. Cover several branches (RAG,
memory, evals, skills, MCP), not just security.

---

## Fix 1: relevance threshold, no junk results (highest priority)

**Problem:** `_search_resources` returns anything with at least one keyword hit.
`jailbreak` returns an unrelated refactoring skill (score 1.0, matched only
`summary` through a substring). An agent will present that as a recommendation.

**Do:**
- Drop results below an absolute minimum score, and drop any result whose
  score is below about 25–30% of the top result's score. Tune both on the eval set.
- Count partial substring matches (`quality == 0.5`) only when the keyword is
  at least 5 characters and the match is a prefix (stem-like), not an
  arbitrary infix.
- When nothing passes, return a clear message:
  `No relevant resources for '<q>'. The KB does not cover this topic.`
  Then list 3–5 of the closest existing tags from `search_tags`, so the agent
  can retry with better terms.
- In the output header, label each result's confidence (`high` / `medium` /
  `low`) and add one line telling agents not to recommend `low` results as
  answers.

**Done when:** both negative cases return no results, and every existing
positive case still passes.

## Fix 2: generic words must not outrank the rare intent term

**Problem:** for "scan MCP servers for vulnerabilities", four unrelated MCP
servers rank above SkillSpector. A match on a `tags` or `branch_topic` word
like "mcp" (weight 4) beats a summary match on the rare word. IDF is applied,
but very common words still carry too much weight.

**Do:**
- Treat words that appear in more than about 15% of resources (agent, agents,
  mcp, tool, tools, coding, ai, llm) as low-information. Down-weight them hard,
  or ignore them entirely when the query has rarer terms.
- Reward coverage of the rarest query terms: the coverage multiplier should be
  IDF-weighted, not a plain count.
- Consider replacing the hand-rolled scorer with real BM25 over the same
  weighted fields (BM25F style). It's a small amount of code and it handles
  saturation and length properly.

**Done when:** the MCP-vulnerabilities and prompt-injection cases put id 150 in
the top 3.

## Fix 3: stemming and topic synonyms

**Problem:** `secure` doesn't find `security`. `vulnerabilities` doesn't match
`vulnerability`. Nothing maps guardrails, jailbreak, injection or exfiltration
to the security topic.

**Do:**
- Normalize English tokens with a light stemmer (suffix stripping: -ies→y,
  -s, -ing, -ed, -ity/-e handling). A small in-house function, or `snowballstemmer`
  if adding a dependency is fine. Stem the query and the index the same way.
- Add an English concept-synonym map next to the Hebrew one, for example
  security ↔ secure, vulnerability, exploit, jailbreak, guardrails, injection,
  exfiltration, sandbox, zero-trust. Keep it in a data file
  (`data/synonyms.json`), not hard-coded, so it can be edited without code changes.

## Fix 4: Hebrew queries actually work

> **Reversed.** Hebrew support was removed: it added noise and hurt precision.
> Don't bring any of this section back; see "English only" in `AGENTS.md`.

**Problem:** `אבטחת סוכנים` returns eval and framework articles and no security
resources. Prefix stripping covers `בלמוכשה`, but construct-state endings like
`אבטחת`/`אבטחה` (ת/ה) and plurals (ים/ות) aren't handled. Only 15 of 202
resources contain Hebrew text, so Hebrew queries depend entirely on the
synonym map. The `query_kb` description already claims Hebrew support.

**Do:**
- Hebrew normalization: strip up to two leading prefix letters, then normalize
  the suffix (ת→ה at the end, drop ים/ות) before the synonym lookup.
- Expand the Hebrew↔English map to cover every top-level branch and the most
  common tags (`search_tags` gives the list).
- Add Hebrew eval cases for at least 5 topics.

## Fix 5: accept `query` as the parameter name

**Problem:** `query_kb(question=...)` and `search_tags(question=...)`. Agents
guess `query` and their first call fails with a validation error.

**Do:** accept both. Make `query` the primary name, keep `question` as a
backward-compatible alias, and update the tool descriptions,
`skills/knowledge-base/SKILL.md`, `README.md` and the self-test. Use the same
name in every search-style tool.

## Fix 6: data quality (in `sync_sheets.py` / `build_auto_tags.py`, not the Sheet)

Ranking can't fix empty fields:
- 10 resources have no `summary`, and 62 have summaries under 50 characters
  ("Vector Databases Explained", "Shared Document/Resource"). Have the sync
  report these (a CI warning or a `data/quality_report.json`), so the curator
  can fix them in the Sheet.
- Tags are inconsistent: ids 157 (security-audit-skill) and 162
  (SkillEvaluator) lack `security`. 20 tags are used only once.
  `repos-in-github` (55 resources) is a structural tag, not a topic. Exclude
  structural tags from scoring, or score them at a very low weight.
- Do not write to the Sheet. The server stays read-only.

## Fix 7 (follow-up, after 0–5): hybrid search with embeddings

With 202 resources, embeddings can be precomputed once per sync and stored in
`data/embeddings.json` (or `.npy`), which costs almost nothing. Use a
multilingual model so Hebrew queries match English summaries. At query time,
combine BM25 and cosine similarity (for example reciprocal-rank fusion), and
apply the Fix 1 threshold to the fused score.

Constraints:
- The MCP server must still start with no network access and no API key.
  Either embed the query locally with a small model, or fall back to BM25-only
  when embeddings are missing.
- Keep `mcp_server.py --self-test` passing and fast.

---

## Constraints for all fixes

- Read-only: never write to the Sheet or to `data/` from the server.
- Don't break the output format other tools parse (`- **id=N** — title | ...`).
  Extend it, don't change it.
- Keep `scripts/setup_mcp.sh` working, and keep `requirements-mcp.txt` minimal.
  Justify any new dependency.
- Run `python -m pytest scripts/test_mcp_server.py scripts/test_eval_queries.py`
  after each fix.

## Suggested order

0 (eval cases) → 5 (param alias, small) → 1 (threshold) → 2 (ranking) →
3 (stemming/synonyms) → 4 (Hebrew) → 6 (data report) → 7 (embeddings).
