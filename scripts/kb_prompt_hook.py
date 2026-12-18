#!/usr/bin/env python3
"""
kb_prompt_hook.py — Claude Code UserPromptSubmit hook.

Reads the user's prompt from stdin (JSON), searches the knowledge base for
relevant resources, and returns them as additionalContext so Claude sees them
before answering.

Install in ~/.claude/settings.json:
  {
    "hooks": {
      "UserPromptSubmit": [{
        "hooks": [{
          "type": "command",
          "command": "python3 /absolute/path/to/scripts/kb_prompt_hook.py"
        }]
      }]
    }
  }

Requires: Python 3.10+, no third-party packages.
Expects data/resources.json at REPO_ROOT (auto-detected from script location).
"""

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RESOURCES_FILE = REPO_ROOT / "data" / "resources.json"

MAX_RESULTS = 5
MIN_KEYWORD_LEN = 2

_STOP = {
    "the", "a", "an", "is", "in", "of", "and", "or", "how", "what",
    "does", "do", "i", "for", "to", "that", "this", "it", "be",
    "can", "you", "me", "my", "we", "use", "make", "add", "get",
    "new", "set", "run", "let", "not", "but", "all", "any", "has",
    "are", "was", "were", "been", "have", "had", "will", "would",
    "should", "could", "about", "with", "from", "into", "just",
    "want", "need", "like", "help", "please", "create", "build",
    "write", "implement", "fix", "update", "change",
}


def search_kb(prompt: str) -> list[dict]:
    """Search resources.json for keywords from the prompt."""
    if not RESOURCES_FILE.exists():
        return []

    keywords = {
        w for w in re.findall(r"\w+", prompt.lower())
        if len(w) >= MIN_KEYWORD_LEN
    } - _STOP

    if not keywords:
        return []

    resources = json.loads(RESOURCES_FILE.read_text(encoding="utf-8"))

    scored: list[tuple[int, dict]] = []
    for r in resources:
        fields = [
            r.get("title", ""), r.get("summary", ""), r.get("notes", ""),
        ]
        fields += r.get("tags", [])
        for p in r.get("placements", []):
            fields += [p.get("branch", ""), p.get("topic", "") or ""]
        haystack = " ".join(fields).lower()
        hits = sum(1 for kw in keywords if kw in haystack)
        if hits >= 1:
            scored.append((hits, r))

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


def main() -> None:
    raw = sys.stdin.read()
    if not raw.strip():
        json.dump({}, sys.stdout)
        return

    try:
        event = json.loads(raw)
    except json.JSONDecodeError:
        json.dump({}, sys.stdout)
        return

    prompt = event.get("prompt", "")
    if not prompt:
        json.dump({}, sys.stdout)
        return

    results = search_kb(prompt)
    context = format_context(results)

    if context:
        json.dump({
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": context,
            }
        }, sys.stdout)
    else:
        json.dump({}, sys.stdout)


if __name__ == "__main__":
    main()
