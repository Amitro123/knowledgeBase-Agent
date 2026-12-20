#!/usr/bin/env python3
"""Unit tests for build_llms_txt.py (llms.txt / llms-full.txt generation)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from build_llms_txt import (
    build_llms_txt,
    build_llms_full_txt,
    write_llms_txt,
    _clean_text,
    _format_resource_line,
)
from build_graph import build_graph


def _sample_resources():
    return [
        {
            "id": 1, "url": "https://a.dev", "title": "Tool A",
            "summary": "An agent framework", "category": "tool",
            "tags": ["tools"], "placements": [{"branch": "tools", "topic": "Agent Framework"}],
            "source_file": "", "created": "2026-01-01", "added_at": "2026-01-01",
            "date_source": "sheet", "notes": "Good tool",
        },
        {
            "id": 2, "url": "https://b.dev", "title": "Paper B",
            "summary": "RAG research", "category": "research",
            "tags": ["learning"], "placements": [{"branch": "learning", "topic": "RAG & Retrieval"}],
            "source_file": "", "created": "2026-02-01", "added_at": "2026-02-01",
            "date_source": "sheet", "notes": "",
        },
        {
            "id": 3, "url": "https://c.dev", "title": "Misc C",
            "summary": "", "category": "other",
            "tags": ["tools"], "placements": [{"branch": "tools", "topic": None}],
            "source_file": "", "created": "", "added_at": "2026-03-01",
            "date_source": "first_seen", "notes": "",
        },
    ]


def _sample_graph(resources=None):
    resources = resources or _sample_resources()
    return build_graph(
        resources,
        branch_labels={"tools": "Tools", "learning": "Learning", "empty": "Empty Tab"},
    )


# ── llms.txt ────────────────────────────────────────────────────────────────

def test_llms_txt_has_title_and_description():
    txt = build_llms_txt(_sample_resources(), _sample_graph())
    assert txt.startswith("# Amit's AI Knowledge Base")
    assert "3 resources" in txt
    assert "3 branches" in txt


def test_llms_txt_contains_data_links():
    txt = build_llms_txt(_sample_resources(), _sample_graph())
    assert "resources.json" in txt
    assert "graph.json" in txt
    assert "llms-full.txt" in txt
    assert "amitro123.github.io" in txt
    assert "raw.githubusercontent.com" in txt


def test_llms_txt_lists_branches_with_counts():
    txt = build_llms_txt(_sample_resources(), _sample_graph())
    assert "### Tools (2 resources)" in txt
    assert "### Learning (1 resources)" in txt
    assert "### Empty Tab (0 resources)" in txt


def test_llms_txt_lists_topics_under_branches():
    txt = build_llms_txt(_sample_resources(), _sample_graph())
    assert "- agent framework (1)" in txt
    assert "- rag & retrieval (1)" in txt


def test_llms_txt_empty_branch_says_no_topics():
    txt = build_llms_txt(_sample_resources(), _sample_graph())
    assert "- (no topics yet)" in txt


def test_llms_txt_branches_sorted_by_count_desc():
    txt = build_llms_txt(_sample_resources(), _sample_graph())
    tools_pos = txt.index("### Tools")
    learning_pos = txt.index("### Learning")
    empty_pos = txt.index("### Empty Tab")
    assert tools_pos < learning_pos < empty_pos


# ── llms-full.txt ───────────────────────────────────────────────────────────

def test_llms_full_contains_all_resources():
    full = build_llms_full_txt(_sample_resources(), _sample_graph())
    assert "Tool A" in full
    assert "https://a.dev" in full
    assert "Paper B" in full
    assert "Misc C" in full


def test_llms_full_groups_by_branch_and_topic():
    full = build_llms_full_txt(_sample_resources(), _sample_graph())
    assert "## Tools" in full
    assert "### agent framework" in full
    assert "## Learning" in full
    assert "### rag & retrieval" in full


def test_llms_full_uncategorised_section():
    full = build_llms_full_txt(_sample_resources(), _sample_graph())
    assert "### (uncategorised)" in full
    assert "Misc C" in full


def test_llms_full_resource_format_with_notes():
    full = build_llms_full_txt(_sample_resources(), _sample_graph())
    assert "- Tool A — https://a.dev — An agent framework | Notes: Good tool" in full


def test_llms_full_resource_without_summary_or_notes():
    full = build_llms_full_txt(_sample_resources(), _sample_graph())
    assert "- Misc C — https://c.dev" in full
    lines_with_misc = [l for l in full.splitlines() if "Misc C" in l]
    assert len(lines_with_misc) == 1
    assert lines_with_misc[0] == "- Misc C — https://c.dev"


def test_llms_full_no_summary_truncation():
    """Full summaries must not be truncated."""
    long_summary = "A " * 200
    resources = [{
        "id": 1, "url": "https://x.dev", "title": "X",
        "summary": long_summary, "category": "tool",
        "tags": ["tools"], "placements": [{"branch": "tools", "topic": None}],
        "source_file": "", "created": "", "added_at": "",
        "date_source": "first_seen", "notes": "",
    }]
    graph = build_graph(resources, branch_labels={"tools": "Tools"})
    full = build_llms_full_txt(resources, graph)
    assert long_summary.strip() in full


# ── _clean_text / _format_resource_line ────────────────────────────────────

def test_clean_text_collapses_whitespace():
    assert _clean_text("  hello   world  ") == "hello world"


def test_clean_text_empty():
    assert _clean_text("") == ""


def test_format_resource_line_all_fields():
    line = _format_resource_line("T", "https://x", "summary", "some notes")
    assert line == "- T — https://x — summary | Notes: some notes"


def test_format_resource_line_no_notes():
    line = _format_resource_line("T", "https://x", "summary", "")
    assert line == "- T — https://x — summary"


def test_format_resource_line_no_summary_no_notes():
    line = _format_resource_line("T", "https://x", "", "")
    assert line == "- T — https://x"


def test_format_resource_line_notes_only():
    line = _format_resource_line("T", "https://x", "", "just notes")
    assert line == "- T — https://x | Notes: just notes"


# ── write_llms_txt (file I/O) ──────────────────────────────────────────────

def test_write_llms_txt_creates_files(tmp_path):
    resources = _sample_resources()
    graph = _sample_graph(resources)
    llms_path = tmp_path / "llms.txt"
    full_path = tmp_path / "llms-full.txt"
    llms, full = write_llms_txt(resources, graph, llms_path, full_path)
    assert llms_path.exists()
    assert full_path.exists()
    assert llms_path.read_text(encoding="utf-8") == llms
    assert full_path.read_text(encoding="utf-8") == full
    assert len(llms) > 0
    assert len(full) > 0


# ── empty input ─────────────────────────────────────────────────────────────

def test_llms_txt_with_no_resources():
    graph = build_graph([], branch_labels={})
    txt = build_llms_txt([], graph)
    assert "# Amit's AI Knowledge Base" in txt
    assert "0 resources" in txt


def test_llms_full_with_no_resources():
    graph = build_graph([], branch_labels={})
    full = build_llms_full_txt([], graph)
    assert "# Amit's AI Knowledge Base" in full
    assert "0 resources" in full


# ── integration with real data ──────────────────────────────────────────────

def test_round_trip_with_real_data_files():
    """Smoke test: if the real data files exist, generate without error."""
    resources_path = Path(__file__).parent.parent / "data" / "resources.json"
    graph_path = Path(__file__).parent.parent / "data" / "graph.json"
    if not resources_path.exists() or not graph_path.exists():
        return
    resources = _load_json(resources_path)
    graph = _load_json(graph_path)
    txt = build_llms_txt(resources, graph)
    full = build_llms_full_txt(resources, graph)
    assert "# Amit's AI Knowledge Base" in txt
    assert len(txt) > 100
    assert len(full) > len(txt)


def _load_json(path):
    import json
    return json.loads(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-v"]))


def test_resource_line_shows_use_when():
    line = _format_resource_line("T", "https://x", "summary", "", "retry a call; back off")
    assert line == "- T — https://x — summary | Use when: retry a call; back off"
