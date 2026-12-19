#!/usr/bin/env python3
"""
mcp_server.py — Read-only MCP server for the knowledgeBase-Agent.

Exposes data/resources.json (generated from Google Sheets) as MCP tools:
  - query_kb(question)         — keyword-search resources, return matches
                                 + full detail of the top hit
  - get_resource(resource_id)  — return full detail of one resource by id
  - search_tags(question, max_results)  — keyword-search the tag index
  - get_tag(tag)               — list every resource carrying a given tag
  - list_branches()            — the branches (sheet tabs) with their topics
  - get_branch(branch)         — one branch: its topics and their resources
  - find_topic(name)           — a topic name across every branch
  - get_node(node_id)          — any graph node with its incoming/outgoing edges
  - list_github_repos(branch)  — every GitHub project (detected from the URL)

The branch tools read data/graph.json, the same graph the web viewer draws
(built by build_graph.py), so an agent and a person navigate one structure.

The server never writes to resources.json, the Sheet, or anything else.
A restart is always safe.

Run via stdio (default for Claude Code / Cursor):
    python scripts/mcp_server.py

Or set MCP_TRANSPORT=streamable-http to serve over HTTP.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from mcp.server.mcpserver import MCPServer

# ── Paths ─────────────────────────────────────────────────────────────────────

ROOT = Path(__file__).resolve().parent.parent
RESOURCES_FILE = ROOT / "data" / "resources.json"
GRAPH_FILE = ROOT / "data" / "graph.json"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_graph import build_graph, github_repo, slugify  # noqa: E402


def _git_version() -> str:
    """Return the short git commit hash, or 'unknown' outside a repo."""
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(ROOT), stderr=subprocess.DEVNULL, text=True,
        ).strip()
    except Exception:
        return "unknown"

# ── Helpers ───────────────────────────────────────────────────────────────────

def _load_resources() -> list[dict]:
    if not RESOURCES_FILE.exists():
        return []
    return json.loads(RESOURCES_FILE.read_text(encoding="utf-8"))


def _load_graph() -> dict:
    """graph.json if present, else built on the fly from resources.json."""
    if GRAPH_FILE.exists():
        return json.loads(GRAPH_FILE.read_text(encoding="utf-8"))
    return build_graph(_load_resources())


class _Graph:
    """Index over graph.json for neighbour lookups."""

    def __init__(self, graph: dict):
        self.nodes = {n["id"]: n for n in graph.get("nodes", [])}
        self.out: dict[str, list[dict]] = {}
        self.inc: dict[str, list[dict]] = {}
        for e in graph.get("edges", []):
            self.out.setdefault(e["source"], []).append(e)
            self.inc.setdefault(e["target"], []).append(e)

    def children(self, node_id: str, rel: str) -> list[dict]:
        return [self.nodes[e["target"]] for e in self.out.get(node_id, [])
                if e["type"] == rel and e["target"] in self.nodes]

    def of_type(self, kind: str) -> list[dict]:
        return [n for n in self.nodes.values() if n["type"] == kind]

    def find_branch(self, query: str) -> dict | None:
        q = slugify(query)
        branches = self.of_type("branch")
        for b in branches:
            if q in (b.get("slug"), slugify(b["label"]), slugify(b["id"].split(":", 1)[-1])):
                return b
        partial = [b for b in branches if q and (q in b["slug"] or b["slug"] in q)]
        return partial[0] if len(partial) == 1 else None


def _node_line(n: dict) -> str:
    if n["type"] == "resource":
        summary = f" | {n['summary']}" if n.get("summary") else ""
        return f"- **{n['id']}** — {n['label']}{summary}"
    if n["type"] == "tag":
        source = f" [{n.get('source', 'curated')}]"
        count = f" ({n.get('count', 0)} resources)"
        return f"- **{n['id']}** — {n['label']}{source}{count}"
    if n["type"] == "kind":
        count = f" ({n.get('count', 0)} resources)"
        return f"- **{n['id']}** — {n['label']}{count}"
    count = f" ({n.get('count', 0)} resources)" if "count" in n else ""
    return f"- **{n['id']}** — {n['label']}{count}"


# Hebrew and English stop words — kept small and targeted, same idea as the
# reference server.  Hebrew prefixes (ב-, ל-, מ-, ו-, כ-, ש-, ה-) attach
# directly to a word, so bidirectional substring matching handles them;
# the stop list just removes standalone noise.
_STOP = {
    "the", "a", "an", "is", "in", "of", "and", "or", "how", "what",
    "does", "do", "i", "for", "to", "that", "this", "it", "be",
    "with", "not", "from", "on", "are", "can", "but", "by", "at",
    "my", "me", "there",
    "הוא", "היא", "הם", "האם", "מה", "מי", "מתי", "כמה",
    "איפה", "איזה", "איזו", "איך", "כיצד",
    "עם", "של", "על", "או", "גם", "רק", "כל", "יש", "אין",
}

_SYNONYMS_FILE = ROOT / "data" / "synonyms.json"

_HEBREW_PREFIXES = "בלמוכשה"

# Relevance thresholds (tuned on the eval set)
_MIN_ABSOLUTE_SCORE = 2.0
_RELATIVE_SCORE_CUTOFF = 0.15

_MIN_REVERSE_LEN = 4

_FIELD_WEIGHTS = {
    "title": 5.0,
    "tags": 4.0,
    "branch_topic": 4.0,
    "summary": 2.0,
    "notes": 1.0,
    "url": 1.0,
    "category": 1.5,
}


def _tokenize(text: str) -> list[str]:
    """Split text into lowercase tokens, keeping order."""
    return [w for w in re.findall(r"\w+", text.lower()) if len(w) >= 2]


# ── Light English stemmer ─────────────────────────────────────────────────────

def _stem_en(word: str) -> str:
    """Lightweight English suffix stripping (Porter-lite).

    Handles the most common inflections so that e.g. 'secure' and 'security'
    reduce to the same stem.  Intentionally simple: no dictionary lookup,
    just suffix rules.
    """
    if len(word) <= 3:
        return word

    # -ies → -y  (vulnerabilities → vulnerability → vulnerabilit)
    if word.endswith("ies") and len(word) > 4:
        word = word[:-3] + "y"
    # -ity → -e  (security → secure)
    if word.endswith("ity") and len(word) > 5:
        word = word[:-3] + "e"
    # -ation → -  (evaluation → evalu)
    elif word.endswith("ation") and len(word) > 7:
        word = word[:-5]
    # -ment → - (management → manage)
    elif word.endswith("ment") and len(word) > 6:
        word = word[:-4]
    # -ness → - (awareness → aware)
    elif word.endswith("ness") and len(word) > 5:
        word = word[:-4]
    # -ing → - (running → runn → run via double-consonant)
    elif word.endswith("ing") and len(word) > 5:
        word = word[:-3]
        if len(word) >= 3 and word[-1] == word[-2]:
            word = word[:-1]
    # -ed → - (automated → automat)
    elif word.endswith("ed") and len(word) > 4:
        word = word[:-2]
        if word.endswith("i"):
            word = word[:-1] + "y"
    # -er → - (scanner → scann → scan)
    elif word.endswith("er") and len(word) > 4:
        word = word[:-2]
        if len(word) >= 3 and word[-1] == word[-2]:
            word = word[:-1]
    # -ly → - (automatically → automatic)
    elif word.endswith("ly") and len(word) > 4:
        word = word[:-2]
    # -s (plural) — but not -ss, -us, -is
    elif word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]

    return word


# ── Hebrew normalization ──────────────────────────────────────────────────────

def _normalize_hebrew(word: str) -> str:
    """Normalize a Hebrew token: strip common prefixes and suffixes.

    Handles construct-state ending ת→ה (אבטחת → אבטחה), and common
    plurals ים/ות.
    """
    if len(word) < 2:
        return word

    # Strip up to two leading prefix letters
    stripped = word
    for _ in range(2):
        if len(stripped) >= 3 and stripped[0] in _HEBREW_PREFIXES:
            stripped = stripped[1:]

    # Suffix normalization
    if len(stripped) >= 3:
        if stripped.endswith("ים") or stripped.endswith("ות"):
            stripped = stripped[:-2]
        elif stripped.endswith("ת"):
            stripped = stripped[:-1] + "ה"

    return stripped


# ── Synonym map (loaded from data/synonyms.json) ─────────────────────────────

def _load_synonyms() -> tuple[dict[str, set[str]], set[str]]:
    """Build a bidirectional synonym lookup and structural-tag set from the
    synonyms data file.  Falls back to an empty map if the file is missing.
    """
    syn_map: dict[str, set[str]] = {}
    structural: set[str] = set()

    if not _SYNONYMS_FILE.exists():
        return syn_map, structural

    data = json.loads(_SYNONYMS_FILE.read_text(encoding="utf-8"))

    # English concept groups: each key + its values form a synonym clique
    for concept, related in data.get("english", {}).items():
        group = {concept.lower()} | {r.lower() for r in related}
        for term in group:
            syn_map.setdefault(term, set()).update(group - {term})

    # Hebrew↔English pairs
    for heb, eng_list in data.get("hebrew", {}).items():
        for eng in eng_list:
            syn_map.setdefault(heb, set()).add(eng.lower())
            syn_map.setdefault(eng.lower(), set()).add(heb)

    structural = {t.lower() for t in data.get("structural_tags", [])}

    return syn_map, structural


_SYNONYM_MAP, _STRUCTURAL_TAGS = _load_synonyms()


def _expand_keywords(keywords: set[str]) -> set[str]:
    """Expand keywords via stemming, Hebrew normalization, and synonyms."""
    expanded: set[str] = set()
    for kw in keywords:
        expanded.add(kw)
        stem = _stem_en(kw)
        if stem != kw:
            expanded.add(stem)

        heb_norm = _normalize_hebrew(kw)
        if heb_norm != kw:
            expanded.add(heb_norm)

        for form in (kw, stem, heb_norm):
            for syn in _SYNONYM_MAP.get(form, ()):
                expanded.add(syn)
                syn_stem = _stem_en(syn)
                if syn_stem != syn:
                    expanded.add(syn_stem)

    return expanded


def _query_term_covered(term: str, matched_keywords: set[str]) -> bool:
    """Check if a query term is covered by matched keywords or their synonyms."""
    if term in matched_keywords:
        return True
    stem = _stem_en(term)
    if stem in matched_keywords:
        return True
    heb_norm = _normalize_hebrew(term)
    if heb_norm in matched_keywords:
        return True
    for form in (term, stem, heb_norm):
        for syn in _SYNONYM_MAP.get(form, ()):
            if syn in matched_keywords or _stem_en(syn) in matched_keywords:
                return True
    return False


def _build_idf(resources: list[dict]) -> dict[str, float]:
    """Approximate IDF: log(N / df) for each word across all resources.

    Also stems each word and stores IDF for stems, so that stemmed query
    terms can look up their IDF.
    """
    import math
    n = len(resources) or 1
    df: dict[str, int] = {}
    for r in resources:
        words = set(_tokenize(
            f"{r.get('title', '')} {r.get('summary', '')} "
            f"{r.get('notes', '')} {' '.join(r.get('tags', []))} "
            f"{' '.join(r.get('auto_tags', []))} "
            f"{r.get('category', '')} "
            f"{' '.join(p.get('branch', '') + ' ' + (p.get('topic') or '') for p in r.get('placements', []))}"
        ))
        stemmed = {_stem_en(w) for w in words}
        all_forms = words | stemmed
        for w in all_forms:
            df[w] = df.get(w, 0) + 1
    return {w: math.log(n / c) for w, c in df.items()}


def _field_match_quality(keyword: str, field_words: set[str],
                         field_stems: set[str]) -> float:
    """Match keyword against field words and their stems.

    Returns 1.0 for exact match (word or stem), 0.5 for prefix-like
    partial match.  Partial substring matches require the keyword to be
    at least 5 chars and the match to be a prefix, not an arbitrary infix.
    """
    kw_stem = _stem_en(keyword)
    kw_heb = _normalize_hebrew(keyword)

    for hw in field_words:
        if keyword == hw or kw_stem == hw:
            return 1.0
        hw_heb = _normalize_hebrew(hw)
        if kw_heb == hw_heb and kw_heb != keyword:
            return 1.0

    for hs in field_stems:
        if kw_stem == hs:
            return 1.0

    if len(keyword) >= 5:
        for hw in field_words:
            if hw.startswith(keyword) or (keyword.startswith(hw) and len(hw) >= _MIN_REVERSE_LEN):
                return 0.5

    # Hebrew bidirectional match (prefix-attachment)
    for hw in field_words:
        hw_heb = _normalize_hebrew(hw)
        if keyword == hw_heb or kw_heb == hw_heb:
            return 1.0

    return 0.0


def _phrase_bonus(query_lower: str, text_lower: str) -> float:
    """Bonus if the full query (or large subphrases) appear as-is."""
    if not query_lower or len(query_lower) < 4:
        return 0.0
    text_norm = text_lower.replace("-", " ")
    bonus = 0.0
    if query_lower in text_norm:
        bonus += 3.0
    else:
        words = query_lower.split()
        if len(words) >= 2:
            for i in range(len(words) - 1):
                bigram = f"{words[i]} {words[i + 1]}"
                if bigram in text_norm:
                    bonus += 1.5
    return bonus


def _search_resources(question: str, resources: list[dict],
                      max_results: int = 10) -> list[tuple[float, dict, list[str]]]:
    """Ranked keyword search with stemming, IDF weighting, and relevance threshold.

    Returns a list of (score, resource, matched_fields) tuples, filtered by
    both an absolute minimum score and a relative cutoff (fraction of the top
    result's score).
    """
    keywords = {w for w in _tokenize(question) if w not in _STOP}
    if not keywords:
        return []

    keywords = _expand_keywords(keywords)
    idf = _build_idf(resources)
    query_lower = question.strip().lower()

    scored: list[tuple[float, dict, list[str]]] = []
    for r in resources:
        placements_text = " ".join(
            f"{p.get('branch', '')} {p.get('topic') or ''}"
            for p in r.get("placements", [])
        )

        # Structural tags (like repos-in-github) get near-zero weight
        all_tags = (r.get("tags", []) or []) + (r.get("auto_tags", []) or [])
        content_tags = [t for t in all_tags if t.lower() not in _STRUCTURAL_TAGS]
        structural_tags = [t for t in all_tags if t.lower() in _STRUCTURAL_TAGS]

        fields = {
            "title": r.get("title", ""),
            "tags": " ".join(content_tags),
            "branch_topic": placements_text,
            "summary": r.get("summary", ""),
            "notes": r.get("notes", "") or "",
            "url": r.get("url", ""),
            "category": r.get("category", ""),
        }
        if structural_tags:
            fields["structural_tags"] = " ".join(structural_tags)

        total_score = 0.0
        matched_fields: list[str] = []
        matched_keywords: set[str] = set()

        for field_name, field_text in fields.items():
            field_words = set(_tokenize(field_text))
            field_stems = {_stem_en(w) for w in field_words}
            if field_name == "structural_tags":
                weight = 0.1
            else:
                weight = _FIELD_WEIGHTS.get(field_name, 1.0)
            field_hit = False

            for kw in keywords:
                quality = _field_match_quality(kw, field_words, field_stems)
                if quality > 0:
                    kw_idf = idf.get(kw, idf.get(_stem_en(kw), 1.0))
                    total_score += weight * kw_idf * quality
                    matched_keywords.add(kw)
                    field_hit = True

            if field_hit and field_name != "structural_tags":
                matched_fields.append(field_name)

        if not matched_keywords:
            continue

        all_text = " ".join(fields.values()).lower()
        total_score += _phrase_bonus(query_lower, all_text)

        # IDF-weighted coverage multiplier: rewards matching the rare terms
        query_terms = {w for w in _tokenize(question) if w not in _STOP}
        if len(query_terms) > 1:
            total_idf = sum(idf.get(qt, idf.get(_stem_en(qt), 1.0))
                            for qt in query_terms)
            covered_idf = sum(
                idf.get(qt, idf.get(_stem_en(qt), 1.0))
                for qt in query_terms
                if _query_term_covered(qt, matched_keywords)
            )
            coverage_ratio = covered_idf / total_idf if total_idf > 0 else 0
            total_score *= coverage_ratio * 2.5

        scored.append((round(total_score, 2), r, matched_fields))

    scored.sort(key=lambda t: -t[0])

    # Apply relevance thresholds
    if not scored:
        return []
    top_score = scored[0][0]
    cutoff = max(_MIN_ABSOLUTE_SCORE, top_score * _RELATIVE_SCORE_CUTOFF)
    filtered = [(s, r, f) for s, r, f in scored if s >= cutoff]

    return filtered[:max_results]


def _format_resource_short(r: dict) -> str:
    tags = ", ".join(r.get("tags", []))
    return (
        f"- **id={r.get('id')}** — {r.get('title', '(no title)')} "
        f"| {r.get('summary', '')}"
        f"{f' | tags: {tags}' if tags else ''}"
    )


def _format_resource_full(r: dict) -> str:
    tags = ", ".join(r.get("tags", []))
    auto_tags = r.get("auto_tags", [])
    kinds = r.get("kinds", [])
    lines = [
        f"id: {r.get('id')}",
        f"title: {r.get('title', '')}",
        f"url: {r.get('url', '')}",
        f"category: {r.get('category', '')}",
        f"tags: {tags}",
    ]
    if auto_tags:
        lines.append(f"concept_tags: {', '.join(auto_tags)}")
    if kinds:
        lines.append(f"kinds: {', '.join(kinds)}")
    lines.extend([
        f"summary: {r.get('summary', '')}",
        f"notes: {r.get('notes', '') or '—'}",
        f"added_at: {r.get('added_at', '')}"
        f"{' (first seen by the sync; the sheet row has no Date)' if not r.get('created') else ''}",
        f"created: {r.get('created', '')}",
    ])
    return "\n".join(lines)


# ── MCP server ────────────────────────────────────────────────────────────────

mcp = MCPServer(
    "knowledgebase-agent",
    version="1.0.0",
    instructions=(
        "This server exposes a read-only AI/ML knowledge base maintained via Google Sheets. "
        "Use query_kb to search by topic (English or Hebrew keywords). "
        "Use get_resource to fetch a specific resource by its numeric id. "
        "Use search_tags to discover which tags exist and how many resources each has. "
        "Use get_tag to list every resource carrying a specific tag. "
        "The knowledge base is also a graph: branches (sheet tabs) contain topics, "
        "topics contain resources. Start with list_branches, drill in with "
        "get_branch, look a topic up across branches with find_topic, and walk "
        "edges from any node with get_node. list_github_repos lists every GitHub "
        "project, wherever it is filed. Resource node ids look like "
        "'resource:12'; the number is the id get_resource takes. "
        "This server never writes to the knowledge base."
    ),
)


@mcp.tool(
    description=(
        "Search the knowledge base by query (keyword or natural-language question). "
        "Returns a ranked list of matching resources with relevance scores "
        "and which fields matched (title, tags, branch_topic, summary, notes). "
        "Accepts English or Hebrew keywords; Hebrew↔English synonyms are "
        "expanded automatically (e.g. אבטחה→security, סוכן→agent). "
        "Title and tag matches score higher than notes. "
        "Full detail of the top match is included. "
        "Optional kind filter narrows to a resource type: "
        "repo, skill, mcp-server, cli, library, article, paper, course, dataset."
    )
)
def query_kb(query: str = "", max_results: int = 10, kind: str = "",
             question: str = "") -> str:
    """Search the KB by query or topic, optionally filtered by kind.

    ``query`` is the primary parameter name; ``question`` is accepted as a
    backward-compatible alias.
    """
    question = (query or question).strip()
    if not question:
        return "Error: 'query' cannot be empty."

    resources = _load_resources()

    if kind:
        kind_lower = kind.strip().lower()
        resources = [r for r in resources if kind_lower in r.get("kinds", [])]
        if not resources:
            all_kinds = sorted({k for r in _load_resources() for k in r.get("kinds", [])})
            return (
                f"No resources with kind '{kind}'. "
                f"Available kinds: {', '.join(all_kinds)}"
            )

    results = _search_resources(question, resources, max_results)

    if not results:
        keywords = set(re.findall(r"\w+", question.lower()))
        if keywords.issubset(_STOP):
            return (
                f"All words in '{question}' are common stop words. "
                "Use topic-specific terms like 'RAG', 'agents', 'MCP', "
                "'vector database', 'כלים', 'מחקר'."
            )

        # Suggest nearby tags so the agent can retry
        all_resources = _load_resources()
        tag_result = search_tags(query=question, max_results=5)
        suggestion = ""
        if "Matching tags" in tag_result or "Matching concept tags" in tag_result:
            suggestion = f"\n\nClosest existing tags:\n{tag_result}"

        return (
            f"No relevant resources for '{question}'"
            f"{f' (kind={kind})' if kind else ''}. "
            f"The KB does not cover this topic.{suggestion}"
        )

    top_score = results[0][0]

    def _confidence(score: float) -> str:
        if score >= top_score * 0.7:
            return "high"
        if score >= top_score * 0.4:
            return "medium"
        return "low"

    lines = ["## Matching resources\n"]
    has_low = False
    for score, m, matched_fields in results:
        conf = _confidence(score)
        if conf == "low":
            has_low = True
        fields_str = ", ".join(matched_fields)
        kinds_str = f" [{', '.join(m.get('kinds', []))}]" if m.get("kinds") else ""
        lines.append(
            f"{_format_resource_short(m)}{kinds_str} "
            f"(score: {score}, confidence: {conf}, matched: {fields_str})"
        )

    if has_low:
        lines.append(
            "\n> **Note:** results marked `low` confidence are weak matches. "
            "Do not recommend them as answers."
        )

    top_score, top, top_fields = results[0]
    lines.append(f"\n---\n### Top match (id={top.get('id')}, score={top_score})\n")
    lines.append(_format_resource_full(top))

    return "\n".join(lines)


@mcp.tool(
    description=(
        "Retrieve the full detail of a specific resource by its numeric id. "
        "Accepts a bare number (150) or the graph-style id ('resource:150'). "
        "Use query_kb first if you don't know the exact id."
    )
)
def get_resource(resource_id: int | str) -> str:
    """Fetch one resource by id."""
    if isinstance(resource_id, str):
        cleaned = resource_id.strip()
        if cleaned.startswith("resource:"):
            cleaned = cleaned[len("resource:"):]
        try:
            resource_id = int(cleaned)
        except ValueError:
            return f"Invalid resource id: '{resource_id}'. Use a number like 150 or 'resource:150'."

    resources = _load_resources()
    for r in resources:
        if r.get("id") == resource_id:
            return _format_resource_full(r)

    candidates = [
        r["id"] for r in resources
        if abs(r.get("id", 0) - resource_id) <= 3
    ]
    hint = f"\nNearby ids: {candidates}" if candidates else ""
    return f"Resource not found: id={resource_id}.{hint}"


@mcp.tool(
    description=(
        "Search the tag index by query keyword. Returns matching tags with their "
        "resource counts — useful for discovering what topics the knowledge "
        "base covers before drilling into specific resources with query_kb. "
        "Bidirectional substring matching supports Hebrew prefixes."
    )
)
def search_tags(query: str = "", max_results: int = 10,
                question: str = "") -> str:
    """Search the tag/category index by keyword.

    ``query`` is the primary parameter; ``question`` is a backward-compatible alias.
    """
    question = (query or question).strip()
    if not question:
        return "Error: 'query' cannot be empty."

    resources = _load_resources()
    tag_counts: dict[str, int] = {}
    auto_tag_counts: dict[str, int] = {}
    for r in resources:
        for t in r.get("tags", []):
            tn = t.strip().lower()
            if tn:
                tag_counts[tn] = tag_counts.get(tn, 0) + 1
        for t in r.get("auto_tags", []):
            tn = t.strip().lower()
            if tn:
                auto_tag_counts[tn] = auto_tag_counts.get(tn, 0) + 1

    if not tag_counts and not auto_tag_counts:
        return "No tags in knowledge base."

    keywords = {w for w in re.findall(r"\w+", question.lower())
                if len(w) >= 2} - _STOP
    if not keywords:
        return f"No usable keywords in '{question}'."

    keywords = _expand_keywords(keywords)

    scored: list[tuple[int, str, int, bool]] = []
    for tag, count in tag_counts.items():
        tag_words = {w for w in re.findall(r"\w+", tag) if len(w) >= 2}
        hits = sum(
            1
            for kw in keywords
            if any(kw in tw or tw in kw for tw in tag_words)
        )
        if hits > 0:
            scored.append((hits, tag, count, False))

    curated_hit = len(scored) > 0
    if not curated_hit:
        for tag, count in auto_tag_counts.items():
            tag_words = {w for w in re.findall(r"\w+", tag) if len(w) >= 2}
            hits = sum(
                1
                for kw in keywords
                if any(kw in tw or tw in kw for tw in tag_words)
            )
            if hits > 0:
                scored.append((hits, tag, count, True))

    scored.sort(key=lambda t: (-t[0], -t[2]))
    top = scored[:max_results]

    if not top:
        fallback_results = _search_resources(question, resources, max_results)
        if not fallback_results:
            return (
                f"No tags found for: '{question}'. "
                "Try query_kb for a broader search."
            )
        lines = [
            f"No tags matched '{question}'. "
            "Falling back to full-text search over all resources:\n"
        ]
        for score, m, matched_fields in fallback_results:
            fields_str = ", ".join(matched_fields)
            lines.append(
                f"{_format_resource_short(m)} "
                f"(score: {score}, matched: {fields_str})"
            )
        return "\n".join(lines)

    is_auto = any(auto for _, _, _, auto in top)
    header = f"Matching concept tags ({len(top)}):" if is_auto else f"Matching tags ({len(top)}):"
    if is_auto:
        header += " (auto-derived from resource text)"
    lines = [header + "\n"]
    for _, tag, count, auto in top:
        label = f"- **{tag}** ({count} resource{'s' if count != 1 else ''})"
        if auto:
            label += " *(concept)*"
        lines.append(label)
    return "\n".join(lines)


@mcp.tool(
    description=(
        "List every resource carrying a specific tag (curated or auto-derived concept tag). "
        "Also accepts a kind name (repo, skill, mcp-server, cli, library, article, paper, course, dataset). "
        "Use search_tags first if you don't know the exact tag name."
    )
)
def get_tag(tag: str) -> str:
    """List all resources with a given tag, concept tag, or kind."""
    tag = tag.strip().lower()
    if not tag:
        return "Error: 'tag' cannot be empty."

    resources = _load_resources()

    curated = [r for r in resources
               if tag in [t.strip().lower() for t in r.get("tags", [])]]
    auto = [r for r in resources
            if tag in [t.strip().lower() for t in r.get("auto_tags", [])]
            and r not in curated]
    by_kind = [r for r in resources
               if tag in r.get("kinds", [])
               and r not in curated and r not in auto]

    matches = curated + auto + by_kind

    if not matches:
        all_tags = set()
        for r in resources:
            all_tags.update(t.strip().lower() for t in r.get("tags", []))
            all_tags.update(t.strip().lower() for t in r.get("auto_tags", []))
            all_tags.update(r.get("kinds", []))
        candidates = [t for t in all_tags if tag in t or t in tag]
        hint = f"\nSimilar tags: {', '.join(sorted(candidates)[:10])}" if candidates else ""
        return f"No resources found with tag '{tag}'.{hint}"

    source_parts = []
    if curated:
        source_parts.append(f"{len(curated)} curated")
    if auto:
        source_parts.append(f"{len(auto)} concept")
    if by_kind:
        source_parts.append(f"{len(by_kind)} by kind")
    source_info = f" ({', '.join(source_parts)})" if len(source_parts) > 1 else ""

    lines = [f"Resources tagged '{tag}' ({len(matches)}){source_info}:\n"]
    for r in matches:
        lines.append(_format_resource_short(r))
    return "\n".join(lines)


@mcp.tool(
    description=(
        "List the knowledge base's branches (one per Google Sheet tab) with "
        "resource and topic counts and their largest topics. Start here to "
        "see how the knowledge base is organised."
    )
)
def list_branches() -> str:
    """Overview of all branches."""
    g = _Graph(_load_graph())
    branches = sorted(g.of_type("branch"), key=lambda b: (-b.get("count", 0), b["label"]))
    if not branches:
        return "No branches in knowledge base."
    lines = [f"Branches ({len(branches)}):\n"]
    for b in branches:
        topics = sorted(g.children(b["id"], "HAS_TOPIC"), key=lambda t: -t.get("count", 0))
        top = ", ".join(t["label"] for t in topics[:5])
        lines.append(
            f"- **{b['label']}** (`{b['slug']}`) — {b.get('count', 0)} resources, "
            f"{len(topics)} topics{f' — top: {top}' if top else ''}"
        )
    return "\n".join(lines)


@mcp.tool(
    description=(
        "Show one branch: every topic in it with its resources, plus resources "
        "filed directly under the branch. Accepts the branch slug or tab title "
        "(e.g. 'repos-in-github' or 'Repos in github')."
    )
)
def get_branch(branch: str) -> str:
    """Topics and resources of one branch."""
    branch = branch.strip()
    if not branch:
        return "Error: 'branch' cannot be empty."
    g = _Graph(_load_graph())
    b = g.find_branch(branch)
    if not b:
        names = ", ".join(sorted(n["slug"] for n in g.of_type("branch")))
        return f"Branch not found: '{branch}'. Branches: {names}"

    lines = [f"## {b['label']} (`{b['id']}`) — {b.get('count', 0)} resources\n"]
    topics = sorted(g.children(b["id"], "HAS_TOPIC"), key=lambda t: (-t.get("count", 0), t["label"]))
    for t in topics:
        lines.append(f"### {t['label']} (`{t['id']}`)")
        lines.extend(_node_line(r) for r in g.children(t["id"], "HAS_RESOURCE"))
        lines.append("")
    direct = g.children(b["id"], "HAS_RESOURCE")
    if direct:
        lines.append("### (no topic)")
        lines.extend(_node_line(r) for r in direct)
    if not topics and not direct:
        lines.append("This branch has no resources yet.")
    return "\n".join(lines).rstrip()


@mcp.tool(
    description=(
        "Find a topic by name across all branches (substring match). The same "
        "topic name can exist in several branches, e.g. 'agent framework' "
        "under both Tools and Repos in github."
    )
)
def find_topic(name: str) -> str:
    """Topics matching a name, grouped by branch."""
    q = name.strip().lower()
    if not q:
        return "Error: 'name' cannot be empty."
    g = _Graph(_load_graph())
    hits = [t for t in g.of_type("topic") if q in t["label"] or t["label"] in q]
    if not hits:
        resources = _load_resources()
        fallback = _search_resources(name, resources, 10)
        if not fallback:
            return f"No topic matching '{name}'. Try list_branches or query_kb."
        lines = [
            f"No topic matching '{name}'. "
            "Falling back to full-text search over all resources:\n"
        ]
        for score, m, matched_fields in fallback:
            fields_str = ", ".join(matched_fields)
            lines.append(
                f"{_format_resource_short(m)} "
                f"(score: {score}, matched: {fields_str})"
            )
        return "\n".join(lines)
    hits.sort(key=lambda t: (-t.get("count", 0), t["id"]))
    lines = [f"Topics matching '{name}' ({len(hits)}):\n"]
    for t in hits:
        branch = g.nodes.get(t.get("branch", ""), {}).get("label", "?")
        lines.append(f"- **{t['label']}** in {branch} (`{t['id']}`) — {t.get('count', 0)} resources")
    return "\n".join(lines)


@mcp.tool(
    description=(
        "Return one graph node (branch, topic or resource) with all its "
        "outgoing and incoming edges and the nodes on the other end. "
        "Takes a prefixed id string: 'branch:tools', "
        "'topic:tools/agent-framework', or 'resource:12'. "
        "Note: get_resource takes a bare number (12) or 'resource:12'; "
        "get_node always requires the prefix."
    )
)
def get_node(node_id: str) -> str:
    """A node and its neighbourhood."""
    node_id = node_id.strip()
    g = _Graph(_load_graph())
    n = g.nodes.get(node_id)
    if not n:
        return (f"Node not found: '{node_id}'. Ids look like 'branch:<slug>', "
                "'topic:<branch>/<topic>' or 'resource:<id>'.")

    fields = {k: v for k, v in n.items() if k not in ("id", "type") and v not in ("", [], None)}
    lines = [f"## {n['label']}", f"id: {n['id']}", f"type: {n['type']}"]
    lines += [f"{k}: {', '.join(v) if isinstance(v, list) else v}"
              for k, v in fields.items() if k != "label"]
    out = g.out.get(node_id, [])
    if out:
        lines.append(f"\n### Outgoing ({len(out)})")
        lines += [f"- -[{e['type']}]-> {_node_line(g.nodes[e['target']])[2:]}"
                  for e in out if e["target"] in g.nodes]
    inc = g.inc.get(node_id, [])
    if inc:
        lines.append(f"\n### Incoming ({len(inc)})")
        lines += [f"- <-[{e['type']}]- {_node_line(g.nodes[e['source']])[2:]}"
                  for e in inc if e["source"] in g.nodes]
    return "\n".join(lines)


@mcp.tool(
    description=(
        "List every GitHub repository in the knowledge base (owner/repo, title, "
        "and the branch › topic it is filed under). Detected from the link, so "
        "it covers repos on any tab, not only 'Repos in github'. Optionally "
        "narrow to one branch (slug or tab title)."
    )
)
def list_github_repos(branch: str = "") -> str:
    """GitHub projects, optionally within one branch."""
    g = _Graph(_load_graph())
    scope = None
    if branch.strip():
        b = g.find_branch(branch)
        if not b:
            names = ", ".join(sorted(n["slug"] for n in g.of_type("branch")))
            return f"Branch not found: '{branch}'. Branches: {names}"
        scope = b["id"]

    def placements(rid: str) -> list[str]:
        out = []
        for e in g.inc.get(rid, []):
            parent = g.nodes.get(e["source"])
            if not parent:
                continue
            if parent["type"] == "topic":
                bid = parent["branch"]
                text = f"{g.nodes[bid]['label']} › {parent['label']}"
            else:
                bid, text = parent["id"], parent["label"]
            if scope is None or bid == scope:
                out.append(text)
        return out

    repos = []
    for n in g.of_type("resource"):
        repo = n.get("github_repo") or github_repo(n.get("url", ""))
        where = placements(n["id"]) if repo else []
        if repo and where:
            repos.append((repo.lower(), repo, n, where))
    if not repos:
        return "No GitHub repositories" + (f" in '{branch}'." if scope else ".")
    repos.sort(key=lambda t: (t[0], t[2]["id"]))
    where_label = f" in {g.nodes[scope]['label']}" if scope else ""
    lines = [f"GitHub repositories ({len(repos)}){where_label}:\n"]
    for _, repo, n, where in repos:
        lines.append(f"- **{repo}** — {n['label']} (`{n['id']}`) — {'; '.join(sorted(set(where)))}")
    return "\n".join(lines)


@mcp.tool(
    description=(
        "Return server metadata: git commit, resource count, data timestamps, "
        "and auto-tag statistics. Use this to verify which version of the "
        "knowledge base and server you are running against."
    )
)
def kb_info() -> str:
    """Server and data version info."""
    resources = _load_resources()
    graph = _load_graph()
    generated_at = graph.get("generated_at", "unknown")
    auto_tagged = sum(1 for r in resources if r.get("auto_tags"))
    total_auto = sum(len(r.get("auto_tags", [])) for r in resources)
    kind_set = sorted({k for r in resources for k in r.get("kinds", [])})
    multi_kind = sum(1 for r in resources if len(r.get("kinds", [])) >= 2)
    tag_nodes = sum(1 for n in graph.get("nodes", []) if n.get("type") == "tag")
    kind_nodes = sum(1 for n in graph.get("nodes", []) if n.get("type") == "kind")
    return (
        f"server_version: {mcp.version}\n"
        f"git_commit: {_git_version()}\n"
        f"resource_count: {len(resources)}\n"
        f"graph_generated_at: {generated_at}\n"
        f"schema_version: {graph.get('schema_version', 'unknown')}\n"
        f"branch_count: {sum(1 for n in graph.get('nodes', []) if n.get('type') == 'branch')}\n"
        f"tag_nodes: {tag_nodes} (curated + auto)\n"
        f"kind_nodes: {kind_nodes}\n"
        f"auto_tagged_resources: {auto_tagged}/{len(resources)}\n"
        f"total_auto_tags: {total_auto}\n"
        f"kinds: {', '.join(kind_set)}\n"
        f"multi_kind_resources: {multi_kind}"
    )


# ── Self-test ─────────────────────────────────────────────────────────────────

def _self_test() -> bool:
    """Run in-process self-test: list tools, run sample queries, exit 0/1."""
    import importlib

    print(f"Knowledge Base MCP Server — self-test")
    print(f"  git commit : {_git_version()}")
    print(f"  server ver : {mcp.version}")
    print()

    resources = _load_resources()
    if not resources:
        print("FAIL: no resources loaded (data/resources.json missing or empty)")
        return False
    print(f"  resources  : {len(resources)}")

    graph = _load_graph()
    branches = sum(1 for n in graph.get("nodes", []) if n.get("type") == "branch")
    print(f"  branches   : {branches}")
    print(f"  graph date : {graph.get('generated_at', 'unknown')}")

    auto_tagged = sum(1 for r in resources if r.get("auto_tags"))
    print(f"  auto-tagged: {auto_tagged}/{len(resources)}")
    print()

    registered_tools = list(mcp._tool_manager._tools.keys())
    print(f"  tools ({len(registered_tools)}): {', '.join(sorted(registered_tools))}")
    print()

    checks: list[tuple[str, bool, str]] = []

    result = query_kb(query="RAG retrieval augmented generation", max_results=3)
    ok = "id=" in result and "score:" in result
    checks.append(("query_kb(query='RAG ...')", ok, "top results returned" if ok else result[:80]))

    result = query_kb(question="security", max_results=3)
    ok = "id=" in result and "score:" in result
    checks.append(("query_kb(question='security')", ok, "backward-compat alias" if ok else result[:80]))

    result = search_tags(query="security")
    ok = "security" in result.lower()
    checks.append(("search_tags(query='security')", ok, "tag found" if ok else result[:80]))

    result = get_resource(1)
    ok = "url:" in result and "title:" in result
    checks.append(("get_resource(1)", ok, "full detail returned" if ok else result[:80]))

    result = list_branches()
    ok = "Branches" in result
    checks.append(("list_branches()", ok, "branches listed" if ok else result[:80]))

    result = kb_info()
    ok = "resource_count:" in result and "git_commit:" in result
    checks.append(("kb_info()", ok, "info returned" if ok else result[:80]))

    result = search_tags(query="ontology")
    ok = "knowledge" in result.lower() or "ontolog" in result.lower()
    checks.append(("search_tags(query='ontology')", ok,
                   "related tag found" if ok else result[:80]))

    result = query_kb(query="security", kind="skill")
    ok = "id=" in result
    checks.append(("query_kb(query='security', kind='skill')", ok,
                   "kind-filtered results" if ok else result[:80]))

    print("  Checks:")
    all_ok = True
    for name, passed, detail in checks:
        status = "PASS" if passed else "FAIL"
        if not passed:
            all_ok = False
        print(f"    [{status}] {name} — {detail}")

    print()
    if all_ok:
        print("Self-test PASSED")
    else:
        print("Self-test FAILED")
    return all_ok


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(0 if _self_test() else 1)

    transport = os.environ.get("MCP_TRANSPORT", "stdio")
    if transport == "streamable-http":
        mcp.run(
            transport="streamable-http",
            host=os.environ.get("MCP_HOST", "0.0.0.0"),
            port=int(os.environ.get("MCP_PORT", "8765")),
        )
    else:
        mcp.run(transport="stdio")
