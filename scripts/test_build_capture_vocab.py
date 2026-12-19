#!/usr/bin/env python3
"""Tests for build_capture_vocab.py (the capture skill's vocabulary file)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from build_capture_vocab import (  # noqa: E402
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
    # The example in the vocabulary file must parse into kinds + canonical topics.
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


def test_data_ingestion_signal_tags_ingestion_tools():
    # The auto-tagger must give data-ingestion to parsers/crawlers/ingestion
    # APIs from their summaries, and not to unrelated resources.
    import copy
    from build_auto_tags import apply_auto_tags
    resources = copy.deepcopy(json.loads(RESOURCES_FILE.read_text(encoding="utf-8")))
    by_title = {r["title"]: r for r in resources}
    if not {"FireCrawl", "run-llama / liteparse", "tensorlake"} <= set(by_title):
        import pytest
        pytest.skip("reference resources not in snapshot")
    for r in resources:
        r.pop("auto_tags", None)
    apply_auto_tags(resources)
    # Count curated tags too: rows tagged in the sheet don't get the auto-tag.
    tagged = {r["title"] for r in resources
              if "data-ingestion" in r.get("auto_tags", []) + r.get("tags", [])}
    assert {"FireCrawl", "run-llama / liteparse", "tensorlake"} <= tagged
    assert "Pinecone" not in tagged and "NVIDIA / SkillSpector" not in tagged


def test_llm_fundamentals_signal():
    import copy
    from build_auto_tags import apply_auto_tags
    resources = copy.deepcopy(json.loads(RESOURCES_FILE.read_text(encoding="utf-8")))
    titles = {"llms-from-scratch", "Unsloth Integration", "Build your own ChatGPT from scratch"}
    if not titles <= {r["title"] for r in resources}:
        import pytest
        pytest.skip("reference resources not in snapshot")
    for r in resources:
        r.pop("auto_tags", None)
    apply_auto_tags(resources)
    from build_auto_tags import canonical_tag
    # The sync canonicalises Category tags ("llms & training" -> llm-fundamentals).
    tagged = {r["title"] for r in resources
              if "llm-fundamentals" in r.get("auto_tags", [])
              + [canonical_tag(t) for t in r.get("tags", [])]}
    assert titles <= tagged
    assert not any("Tool Calling" in t for t in tagged)


def test_vocab_allows_up_to_three_kinds():
    text = _real_prompt()
    assert "1–3 kinds" in text and "1–2 kinds" not in text
    assert "| `product` |" in text
