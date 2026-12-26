#!/usr/bin/env python3
"""
kb_prompt_hook.py — Claude Code UserPromptSubmit hook.

Reads the user's prompt from stdin (JSON), searches the knowledge base for
relevant resources, and returns them as additionalContext so Claude sees them
before answering.

ALWAYS exits 0 and writes valid JSON to stdout.  On any error (bad input,
missing files, corrupt JSON) it writes {}.

Install in ~/.claude/settings.json — see docs/agent-setup.md.
Requires: Python 3.11+, no third-party packages.
"""

import json
import math
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RESOURCES_FILE = REPO_ROOT / "data" / "resources.json"

MAX_RESULTS = 5
MIN_KEYWORD_LEN = 2
MIN_SCORE = 2.5

_STOP = {
    "the", "a", "an", "is", "in", "of", "and", "or", "how", "what",
    "does", "do", "i", "for", "to", "that", "this", "it", "be",
    "can", "you", "me", "my", "we", "our", "us", "use", "make", "add",
    "get", "new", "set", "run", "let", "not", "but", "all", "any", "has",
    "are", "was", "were", "been", "have", "had", "will", "would",
    "should", "could", "about", "with", "from", "into", "just",
    "want", "need", "like", "help", "please", "create", "build",
    "write", "implement", "fix", "update", "change", "find", "look",
    "some", "tool", "tools", "agent", "agents", "plan", "plans",
    "library", "framework", "code", "file", "project",
    "think", "know", "show", "give", "tell", "see", "try",
    "good", "best", "better", "also", "then", "when", "which",
    "there", "here", "where", "more", "very", "much", "many",
    "only", "other", "each", "every", "been", "being", "both",
    "readme", "line", "lines", "typo", "error", "bug", "test",
    "tests", "pull", "request", "merge", "branch", "commit",
    "push", "open", "close", "move", "copy", "delete", "remove",
    "work", "working", "works", "thing", "things", "stuff",
    "way", "ways", "time", "day", "days", "today", "yesterday",
    "going", "done", "using", "used", "first", "last", "next",
    "אני", "צריך", "של", "את", "על", "עם", "או", "גם", "רק",
    "כל", "יש", "אין", "לי", "מה", "איך", "למה", "כמה",
    "הם", "הן", "היא", "הוא", "אנחנו", "אתם", "אתה", "את",
    "טוב", "רוצה", "חושב", "יודע", "אפשר", "צריכים",
}

_HE_TO_EN = {
    "אונטולוגיה": "ontology",
    "גרף ידע": "knowledge graph",
    "גרף": "graph",
    "ידע": "knowledge",
    "אבטחה": "security",
    "סקיל": "skill",
    "סקילס": "skill",
    "סקילים": "skill",
    "זיכרון": "memory",
    "סוכן": "agent framework",
    "סוכנים": "agent framework",
    "כלי": "tool",
    "כלים": "tools",
    "מחקר": "research",
    "למידה": "learning",
    "אוטומציה": "automation",
}


def _translate_hebrew(text: str) -> str:
    """Expand Hebrew terms to their English equivalents."""
    result = text
    for he, en in sorted(_HE_TO_EN.items(), key=lambda x: -len(x[0])):
        if he in result:
            result = result.replace(he, f" {en} ")
    return result


def _expand_phrases(text: str) -> list[str]:
    """Extract multi-word phrases and hyphen/space variants."""
    phrases = []
    text_lower = text.lower()
    hyphenated = re.findall(r"\b\w+[-]\w+(?:[-]\w+)*\b", text_lower)
    for h in hyphenated:
        spaced = h.replace("-", " ")
        phrases.append(h)
        phrases.append(spaced)

    two_word = re.findall(r"\b([a-z]{3,})\s+([a-z]{3,})\b", text_lower)
    for w1, w2 in two_word:
        compound = f"{w1} {w2}"
        hyphen = f"{w1}-{w2}"
        if compound not in [p for p in phrases]:
            phrases.append(compound)
            phrases.append(hyphen)

    return phrases


def _extract_keywords(prompt: str) -> tuple[set[str], list[str]]:
    """Return (single_keywords, phrase_variants) from a prompt."""
    translated = _translate_hebrew(prompt)
    words = {
        w for w in re.findall(r"\w+", translated.lower())
        if len(w) >= MIN_KEYWORD_LEN and not w.isdigit()
    } - _STOP
    phrases = _expand_phrases(translated)
    return words, phrases


def _build_haystack(r: dict) -> str:
    """Build a searchable text blob from a resource."""
    fields = [
        r.get("title", ""), r.get("summary", ""), r.get("notes", ""),
    ]
    fields += r.get("tags", [])
    for p in r.get("placements", []):
        fields += [p.get("branch", ""), p.get("topic", "") or ""]
    return " ".join(fields).lower()


def search_kb(prompt: str) -> list[dict]:
    """Search resources.json with IDF-weighted whole-word matching."""
    try:
        if not RESOURCES_FILE.exists():
            return []
        resources = json.loads(RESOURCES_FILE.read_text(encoding="utf-8"))
        if not isinstance(resources, list):
            return []
    except (json.JSONDecodeError, OSError):
        return []

    keywords, phrases = _extract_keywords(prompt)
    if not keywords and not phrases:
        return []

    haystacks = {r.get("id"): _build_haystack(r) for r in resources}
    n_docs = len(resources)

    doc_freq: dict[str, int] = {}
    for kw in keywords:
        pattern = re.compile(r"\b" + re.escape(kw) + r"\b")
        count = sum(1 for h in haystacks.values() if pattern.search(h))
        doc_freq[kw] = count

    scored: list[tuple[float, dict]] = []
    for r in resources:
        haystack = haystacks[r.get("id")]
        score = 0.0

        for kw in keywords:
            pattern = re.compile(r"\b" + re.escape(kw) + r"\b")
            if pattern.search(haystack):
                df = doc_freq.get(kw, 1)
                idf = math.log(1 + n_docs / max(df, 1))
                score += idf

        for phrase in phrases:
            if phrase in haystack:
                score += 2.0

        if score >= MIN_SCORE:
            scored.append((score, r))

    scored.sort(key=lambda t: -t[0])
    return [r for _, r in scored[:MAX_RESULTS]]


def format_context(results: list[dict]) -> str:
    """Format search results as context text."""
    if not results:
        return ""
    lines = ["[Knowledge Base — top matches for this prompt]"]
    for r in results:
        summary = r.get("summary", "")
        branches = ", ".join(
            p.get("branch", "") for p in r.get("placements", [])
        )
        line = f"- {r['title']} — {r['url']}"
        if summary:
            line += f" — {summary}"
        if branches:
            line += f" [{branches}]"
        lines.append(line)
    return "\n".join(lines)


def _safe_output(obj: dict) -> None:
    """Write JSON to stdout and exit 0."""
    try:
        json.dump(obj, sys.stdout)
    except Exception:
        sys.stdout.write("{}")
    sys.exit(0)


def main() -> None:
    try:
        raw = sys.stdin.read()
    except Exception:
        _safe_output({})

    if not raw or not raw.strip():
        _safe_output({})

    try:
        event = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        _safe_output({})

    if not isinstance(event, dict):
        _safe_output({})

    prompt = event.get("prompt", "")
    if not isinstance(prompt, str) or not prompt.strip():
        _safe_output({})

    results = search_kb(prompt)
    context = format_context(results)

    if context:
        _safe_output({
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": context,
            }
        })
    else:
        _safe_output({})


if __name__ == "__main__":
    try:
        main()
    except Exception:
        try:
            json.dump({}, sys.stdout)
        except Exception:
            sys.stdout.write("{}")
        sys.exit(0)
