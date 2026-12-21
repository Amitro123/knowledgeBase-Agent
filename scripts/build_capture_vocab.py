#!/usr/bin/env python3
"""Generate skills/knowledgebase-capture/references/vocabulary.md: the closed
vocabulary the capture skill (used by Grok and Claude) tags links with.

It lists the *current* tabs with their existing Categories, the canonical
topic tags (data/tag_aliases.json) and the kind labels.  A closed vocabulary
keeps the graph connected: two resources are linked only if they share the
same tag string.  The workflow and column rules live in the skill's SKILL.md;
this file is only the vocabulary, so the two never contradict each other.

Run after every sync (sync_sheets.py does), or by hand:
    python scripts/build_capture_vocab.py
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from build_auto_tags import KIND_LABELS, canonical_tag  # noqa: E402
from build_graph import (RELATION_HELP, RELATION_TYPES, STATUS_HELP, STATUS_VALUES,  # noqa: E402
                         TABS_FILE, slugify)

REPO_ROOT = Path(__file__).resolve().parent.parent
RESOURCES_FILE = REPO_ROOT / "data" / "resources.json"
GRAPH_FILE = REPO_ROOT / "data" / "graph.json"
TAG_ALIASES_FILE = REPO_ROOT / "data" / "tag_aliases.json"
OUT_FILE = REPO_ROOT / "skills" / "knowledgebase-capture" / "references" / "vocabulary.md"

KIND_HELP = {
    "repo": "a source-code repository (GitHub, GitLab)",
    "skill": "an agent skill or skill tooling (SKILL.md, skill libraries, skill scanners)",
    "mcp-server": "it is (or ships) an MCP server",
    "cli": "it is used as a command-line tool",
    "library": "a package you import (pip/npm/cargo)",
    "paper": "a research paper (arXiv, proceedings)",
    "course": "a course or structured curriculum",
    "dataset": "a dataset or benchmark data",
    "article": "a blog post, guide, docs page, social post, or a single document on GitHub (an RFD, a spec)",
    "product": "a hosted product, app or managed service (SaaS), not mainly a code repo",
}


def _load(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def tabs_with_topics(resources: list[dict], graph: dict) -> list[tuple[str, list[tuple[str, int]]]]:
    """[(tab label, [(category, count), ...most used first])], all tabs incl. empty."""
    labels = {n["slug"]: n["label"] for n in graph.get("nodes", []) if n.get("type") == "branch"}
    topics: dict[str, Counter] = {slug: Counter() for slug in labels}
    for r in resources:
        for p in r.get("placements", []) or []:
            slug, topic = p.get("branch"), p.get("topic")
            if slug and topic:
                topics.setdefault(slug, Counter())[topic] += 1
    order = sorted(labels, key=lambda s: -sum(topics[s].values()))
    return [(labels[s], topics[s].most_common()) for s in order]


def canonical_tag_counts(resources: list[dict], canonical: dict) -> list[tuple[str, int, list[str]]]:
    """[(canonical tag, resources carrying it, sample aliases)], most used first."""
    counts: Counter = Counter()
    for r in resources:
        seen = {canonical_tag(t) for t in (r.get("tags", []) or []) + (r.get("auto_tags", []) or [])}
        counts.update(t for t in seen if t in canonical)
    rows = [(tag, counts.get(tag, 0), [a for a in aliases if a != tag][:3])
            for tag, aliases in canonical.items()]
    return sorted(rows, key=lambda t: (-t[1], t[0]))


def build_prompt(resources: list[dict], graph: dict, aliases: dict) -> str:
    canonical = aliases.get("canonical", {})
    snapshot = graph.get("generated_at", "unknown")

    defined = json.loads(TABS_FILE.read_text(encoding="utf-8"))["tabs"] if TABS_FILE.exists() else []
    counts = {slugify(label): dict((c.lower(), n) for c, n in topics)
              for label, topics in tabs_with_topics(resources, graph)}
    tab_lines = []
    for t in defined:
        n_tab = sum(counts.get(slugify(t["name"]), {}).values())
        tab_lines += ["", f"### {t['name']} ({n_tab})", "", t.get("about", ""), "",
                      "| Category | What goes there | Rows |", "|---|---|---|"]
        for c in t.get("categories", []):
            n = counts.get(slugify(t["name"]), {}).get(c["name"].lower(), 0)
            tab_lines.append(f"| {c['name']} | {c.get('about', '')} | {n} |")
    defined_slugs = {slugify(t["name"]) for t in defined}
    retired = [(label, topics) for label, topics in tabs_with_topics(resources, graph)
               if slugify(label) not in defined_slugs and topics]
    if retired:
        tab_lines += ["", "### Tabs being retired (move their rows; never add to them)", "",
                      "| Tab | Rows |", "|---|---|"]
        tab_lines += [f"| {label} | {sum(n for _, n in topics)} |" for label, topics in retired]

    tag_lines = [
        f"| `{tag}` | {n} | {', '.join(al) if al else ''} |"
        for tag, n, al in canonical_tag_counts(resources, canonical)
    ]
    kind_lines = [f"| `{k}` | {KIND_HELP.get(k, '')} |" for k in sorted(KIND_LABELS)]
    relation_lines = [f"| `{t}` | {RELATION_HELP[t]} |" for t in RELATION_TYPES]
    status_lines = [f"| `{st}` | {STATUS_HELP[st]} |" for st in STATUS_VALUES]

    return f"""<!-- Generated by scripts/build_capture_vocab.py from the KB snapshot of {snapshot}.
     Do not edit by hand: change data/tabs.json / data/tag_aliases.json and re-run. -->

# Capture vocabulary

The tabs, Categories and tags to use when writing a row (see SKILL.md for the
workflow and column rules). Resources are connected in the graph **only
through identical tags, tabs and Categories**: a tag spelled differently is a
new, unconnected node. Use these values exactly as written.

Snapshot: {snapshot}. Rows added since then are not counted.

## Tabs and their Categories

A closed list (`data/tabs.json`). The tab and the Category say what a
resource is **about**; the Tags column says what it **is** (repo, skill,
article…). Use only these tabs and Categories, spelled as written. If a link
fits none, use the closest one and say so in the reply: a new tab or Category
is added to `data/tabs.json` first, never invented in the sheet.
{chr(10).join(tab_lines)}

## Tags column

Comma-separated, lower case: **1–3 kinds** (every kind that applies) + **1–4 topic tags**.
Example (NVIDIA / SkillSpector): `repo, cli, skill, security`.

### Kinds (what it *is*: at least one, up to 3)

| Kind | Use when |
|---|---|
{chr(10).join(kind_lines)}

### Topics (what it's *about*, 1–4)

Write the canonical tag (first column), not an alias.

| Tag | Resources | Means the same as |
|---|---|---|
{chr(10).join(tag_lines)}

Rules:
- Tag what the resource is **mainly** about, not every word in the README.
  A memory library that mentions RAG once is `memory`, not `rag`.
- Prefer fewer, accurate tags over many loose ones.
- If no topic tag fits, you may add **one** new tag: lower case, singular,
  hyphenated (e.g. `prompt-caching`), generic enough that other links will
  reuse it. Add `NEW TAG: <tag> because <reason>` to the end of Review/Notes
  so the curator can review it.

## Relations column (optional)

Typed links to other rows, only when you know them for sure (from the README,
the docs or the user). A direct comparison with another project in the source
(a comparison table or section) counts as `alternative_to`; a shared topic or
tag does not. Format: `type: <link or id>, <link or id>; type: <link>`.
Write the target's Link exactly as it is in the sheet; the target must be a
row in the sheet already (add it first if it isn't).
Example (a library that replaces another and runs on LangChain):
`superseded_by: https://github.com/org/new-lib; built_on: https://github.com/langchain-ai/langchain`

| Type | Use when |
|---|---|
{chr(10).join(relation_lines)}

Write each link once: `alternative_to` and `integrates_with` already read both
ways, and `built_on` / `superseded_by` are written on the row that points to
the target.

## Status column (optional)

| Status | Use when |
|---|---|
{chr(10).join(status_lines)}

Don't delete a row because a tool died or was replaced: set Status (and
`superseded_by` in Relations if something replaced it), so agents stop
recommending it but still know what replaced it.
"""


def write_capture_vocab() -> str:
    text = build_prompt(_load(RESOURCES_FILE), _load(GRAPH_FILE), _load(TAG_ALIASES_FILE))
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(text, encoding="utf-8")
    return text


if __name__ == "__main__":
    out = write_capture_vocab()
    print(f"Wrote {OUT_FILE.relative_to(REPO_ROOT)} ({len(out)} bytes)")
