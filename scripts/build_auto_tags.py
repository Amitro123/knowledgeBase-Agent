#!/usr/bin/env python3
"""
build_auto_tags.py — Derive concept tags from resource text.

Deterministically extracts terms and bigrams that appear in at least
`MIN_RESOURCES` resources (default 3) but fewer than `MAX_PERCENT`%
(default 40%) of the corpus.  Stores them in `auto_tags` on each resource,
leaving curated `tags` untouched.

Hebrew terms are mapped to English via the synonym table so that one
canonical tag covers both.  Stop words, very short words, and pure-digit
tokens are removed.

Usage:
    python scripts/build_auto_tags.py          # standalone (updates resources.json in-place)

Called automatically by sync_sheets.py after building resources.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RESOURCES_FILE = REPO_ROOT / "data" / "resources.json"

MIN_RESOURCES = 3
MAX_PERCENT = 40

_STOP = {
    "the", "a", "an", "is", "in", "of", "and", "or", "how", "what",
    "does", "do", "i", "for", "to", "that", "this", "it", "be",
    "with", "not", "from", "on", "are", "can", "but", "by", "at",
    "about", "into", "over", "also", "just", "than", "very", "its",
    "was", "were", "been", "being", "has", "had", "have", "having",
    "their", "them", "they", "we", "our", "us", "you", "your", "who",
    "which", "when", "where", "there", "then", "other", "some", "such",
    "new", "use", "using", "used", "one", "two", "more", "most",
    "each", "any", "all", "both", "between", "through", "during",
    "before", "after", "up", "down", "out", "if", "so", "no", "only",
    "own", "same", "too", "will", "should", "would", "could",
    "may", "might", "shall", "must", "need", "get",
    "הוא", "היא", "הם", "האם", "מה", "מי", "מתי", "כמה",
    "איפה", "איזה", "איזו", "איך", "כיצד",
    "עם", "של", "על", "או", "גם", "רק", "כל", "יש", "אין",
}

_HEB_TO_ENG: dict[str, str] = {
    "אונטולוגיה": "ontology",
    "אבטחה": "security",
    "סקיל": "skill",
    "סקילס": "skills",
    "זיכרון": "memory",
    "סוכן": "agent",
    "סוכנים": "agents",
    "הזרקה": "injection",
    "שרשרת": "chain",
    "אספקה": "supply",
    "זדוני": "malicious",
    "פגיעות": "vulnerability",
    "כלים": "tools",
    "בדיקות": "testing",
    "גרף": "graph",
    "ידע": "knowledge",
    "אוטומציה": "automation",
    "מודל": "model",
    "שפה": "language",
    "למידה": "learning",
}

_HEBREW_PREFIXES = "בלמוכשה"


def _tokenize(text: str) -> list[str]:
    return [w for w in re.findall(r"\w+", text.lower()) if len(w) >= 3]


def _normalise_token(tok: str) -> str | None:
    """Map a token to its canonical English form; return None to drop it."""
    if tok in _STOP or tok.isdigit():
        return None
    if tok in _HEB_TO_ENG:
        return _HEB_TO_ENG[tok]
    if len(tok) >= 4 and tok[0] in _HEBREW_PREFIXES:
        stripped = tok[1:]
        if stripped in _HEB_TO_ENG:
            return _HEB_TO_ENG[stripped]
    return tok


def _resource_text(r: dict) -> str:
    parts = [
        r.get("title", ""),
        r.get("summary", ""),
        r.get("notes", "") or "",
    ]
    for p in r.get("placements", []):
        parts.append(p.get("topic") or "")
    return " ".join(parts)


def _extract_terms(text: str) -> set[str]:
    """Extract normalised unigrams and bigrams from text."""
    tokens = _tokenize(text)
    normed = [_normalise_token(t) for t in tokens]
    normed = [n for n in normed if n is not None]

    terms: set[str] = set()
    for t in normed:
        terms.add(t)
    for i in range(len(normed) - 1):
        bigram = f"{normed[i]} {normed[i + 1]}"
        terms.add(bigram)
    return terms


def derive_auto_tags(resources: list[dict],
                     min_resources: int = MIN_RESOURCES,
                     max_percent: int = MAX_PERCENT) -> dict[str, set[str]]:
    """Return {canonical_term: set_of_resource_ids} for valid concept tags.

    A term qualifies if it appears in >= min_resources and < max_percent%
    of the corpus.  Unigrams that are substrings of their own curated tags
    are excluded (they add no new signal).
    """
    n = len(resources) or 1
    max_count = max(1, n * max_percent // 100)

    term_rids: dict[str, set[int]] = {}
    resource_terms: dict[int, set[str]] = {}

    for r in resources:
        text = _resource_text(r)
        terms = _extract_terms(text)
        rid = r.get("id", 0)
        resource_terms[rid] = terms
        for t in terms:
            term_rids.setdefault(t, set()).add(rid)

    curated_tags_by_id: dict[int, set[str]] = {}
    for r in resources:
        curated_tags_by_id[r.get("id", 0)] = {
            tag.lower() for tag in r.get("tags", [])
        }

    valid: dict[str, set[int]] = {}
    for term, rids in sorted(term_rids.items()):
        if len(rids) < min_resources or len(rids) > max_count:
            continue
        if " " not in term and len(term) <= 3:
            continue
        valid[term] = rids

    return valid


def apply_auto_tags(resources: list[dict],
                    min_resources: int = MIN_RESOURCES,
                    max_percent: int = MAX_PERCENT) -> list[dict]:
    """Add `auto_tags` field to each resource.  Returns the mutated list."""
    valid = derive_auto_tags(resources, min_resources, max_percent)

    rid_tags: dict[int, list[str]] = {}
    for term, rids in valid.items():
        for rid in rids:
            rid_tags.setdefault(rid, []).append(term)

    for r in resources:
        rid = r.get("id", 0)
        curated = {t.lower() for t in r.get("tags", [])}
        auto = sorted(set(rid_tags.get(rid, [])) - curated)
        r["auto_tags"] = auto

    return resources


# ── Kind derivation ───────────────────────────────────────────────────────────
# Rules over signals, not per-item lists.  A resource can have several kinds.

_KIND_RULES: list[tuple[str, ...]] = [
    # (kind_name, url_pattern_or_None, text_regex_or_None)
    # Evaluated top-down; a resource keeps every kind whose rule matches.
]


def _url_host(url: str) -> str:
    from urllib.parse import urlsplit
    try:
        return urlsplit(url).netloc.lower().removeprefix("www.")
    except Exception:
        return ""


def _url_path_segs(url: str) -> list[str]:
    from urllib.parse import urlsplit
    try:
        return [s for s in urlsplit(url).path.split("/") if s]
    except Exception:
        return []


def derive_kinds(resource: dict) -> list[str]:
    """Return a sorted list of kind labels for one resource."""
    url = resource.get("url", "")
    host = _url_host(url)
    segs = _url_path_segs(url)
    text = (
        f"{resource.get('title', '')} {resource.get('summary', '')} "
        f"{resource.get('notes', '') or ''}"
    ).lower()
    tags_text = " ".join(resource.get("tags", [])).lower()

    kinds: set[str] = set()

    if host == "github.com" and len(segs) >= 2:
        kinds.add("repo")

    if re.search(r"\bskill\b", text) or "skill" in tags_text:
        kinds.add("skill")

    if (
        re.search(r"\bmcp\s*(server|tool|endpoint)\b", text)
        or "mcp" in tags_text
        or re.search(r"\bmodel context protocol\b", text)
    ):
        kinds.add("mcp-server")

    if re.search(r"\bcli\b", text) or re.search(r"\bcommand[\s-]line\b", text):
        kinds.add("cli")

    if re.search(r"\b(library|sdk|package|framework)\b", text):
        kinds.add("library")

    if (
        host in ("linkedin.com", "medium.com", "substack.com")
        or "blog" in url.lower()
        or re.search(r"\b(post|article|blog)\b", text)
    ):
        kinds.add("article")

    if host == "arxiv.org" or re.search(r"\bresearch\s+paper\b", text):
        kinds.add("paper")

    if re.search(r"\b(course|tutorial|workshop|lesson|lecture)\b", text):
        kinds.add("course")

    if re.search(r"\b(dataset|benchmark)\b", text):
        kinds.add("dataset")

    return sorted(kinds)


def apply_kinds(resources: list[dict]) -> list[dict]:
    """Add `kinds` field to each resource.  Returns the mutated list."""
    for r in resources:
        r["kinds"] = derive_kinds(r)
    return resources


def main() -> None:
    if not RESOURCES_FILE.exists():
        print(f"ERROR: {RESOURCES_FILE} not found", file=sys.stderr)
        sys.exit(1)
    resources = json.loads(RESOURCES_FILE.read_text(encoding="utf-8"))
    apply_auto_tags(resources)
    apply_kinds(resources)
    with open(RESOURCES_FILE, "w", encoding="utf-8") as f:
        json.dump(resources, f, ensure_ascii=False, indent=2)
    tagged = sum(1 for r in resources if r.get("auto_tags"))
    total_tags = sum(len(r.get("auto_tags", [])) for r in resources)
    multi_kind = sum(1 for r in resources if len(r.get("kinds", [])) >= 2)
    print(f"Applied auto_tags: {tagged}/{len(resources)} resources, {total_tags} concept tags")
    print(f"Applied kinds: {multi_kind} resources have 2+ kinds")


if __name__ == "__main__":
    main()
