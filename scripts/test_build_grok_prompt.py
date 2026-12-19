#!/usr/bin/env python3
"""Tests for build_grok_prompt.py (the capture agent's vocabulary prompt)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from build_grok_prompt import (  # noqa: E402
    GRAPH_FILE, RESOURCES_FILE, TAG_ALIASES_FILE, build_prompt,
)
from build_auto_tags import KIND_LABELS  # noqa: E402
from sync_sheets import parse_sheet_tags  # noqa: E402


def _real_prompt() -> str:
    load = lambda p: json.loads(p.read_text(encoding="utf-8"))  # noqa: E731
    return build_prompt(load(RESOURCES_FILE), load(GRAPH_FILE), load(TAG_ALIASES_FILE))


def test_prompt_lists_every_tab_canonical_tag_and_kind():
    text = _real_prompt()
    graph = json.loads(GRAPH_FILE.read_text(encoding="utf-8"))
    for n in graph["nodes"]:
        if n["type"] == "branch":
            assert f"| {n['label']} |" in text, n["label"]
    canonical = json.loads(TAG_ALIASES_FILE.read_text(encoding="utf-8"))["canonical"]
    for tag in canonical:
        assert f"| `{tag}` |" in text, tag
    for k in KIND_LABELS:
        assert f"| `{k}` |" in text, k


def test_example_tags_round_trip_through_sync_parser():
    # The example row in the prompt must parse into kinds + canonical topics.
    topics, kinds = parse_sheet_tags("repo, cli, skill, security")
    assert kinds == ["cli", "repo", "skill"]
    assert topics == ["security"]


def test_tiny_graph():
    resources = [{"id": 1, "tags": ["security"], "auto_tags": [],
                  "placements": [{"branch": "security", "topic": "Skill Security"}]}]
    graph = {"generated_at": "x", "nodes": [
        {"type": "branch", "slug": "security", "label": "Security"},
        {"type": "branch", "slug": "observability", "label": "Observability"}]}
    aliases = {"canonical": {"security": ["security", "skill security"]}}
    text = build_prompt(resources, graph, aliases)
    assert "Skill Security (1)" in text
    assert "(empty: create the first Category)" in text
    assert "| `security` | 1 | skill security |" in text
