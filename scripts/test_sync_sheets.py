#!/usr/bin/env python3
"""Unit tests for sync_sheets.py mapping / dedup logic (no API calls)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from sync_sheets import (
    normalise_url,
    parse_date,
    earlier,
    normalise_category,
    tab_to_tag,
    rows_to_entries,
    merge_entries,
    build_resources,
    parse_sheet_tags,
)


# ── normalise_url ───────────────────────────────────────────────────────────

def test_normalise_url_strips_fragment_and_trailing_slash():
    assert normalise_url("https://Example.COM/path/#frag") == "https://example.com/path"

def test_normalise_url_empty():
    assert normalise_url("") == ""
    assert normalise_url("   ") == ""

def test_normalise_url_preserves_query():
    assert normalise_url("https://x.com/p?q=1") == "https://x.com/p?q=1"


# ── parse_date ──────────────────────────────────────────────────────────────

def test_parse_date_iso():
    assert parse_date("2026-01-15") == "2026-01-15"

def test_parse_date_slash():
    assert parse_date("15/01/2026") == "2026-01-15"

def test_parse_date_empty():
    assert parse_date("") == ""

def test_parse_date_garbage():
    assert parse_date("no date here") == ""


# ── earlier ─────────────────────────────────────────────────────────────────

def test_earlier():
    assert earlier("2025-01-01", "2026-06-01") == "2025-01-01"
    assert earlier("", "2026-06-01") == "2026-06-01"
    assert earlier("2025-01-01", "") == "2025-01-01"


# ── normalise_category ─────────────────────────────────────────────────────

def test_normalise_category():
    assert normalise_category("Tool") == "tool"
    assert normalise_category("TOOLS") == "tool"
    assert normalise_category("tutorial") == "tutorial"
    assert normalise_category("bananas") == "other"


# ── tab_to_tag ──────────────────────────────────────────────────────────────

def test_tab_to_tag():
    assert tab_to_tag("AI Solutions-linkedin") == "ai-solutions-linkedin"
    assert tab_to_tag("Repos in github") == "repos-in-github"
    assert tab_to_tag("MCP") == "mcp"


# ── rows_to_entries ─────────────────────────────────────────────────────────

def test_rows_to_entries_basic():
    rows = [
        ["Date", "Link", "Name/Author", "Function/Summary", "Category", "Review/Notes"],
        ["2026-01-01", "https://example.com", "Example", "A summary", "tool", "Great resource"],
        ["", "https://other.com", "Other", "Another", "", ""],
    ]
    entries = rows_to_entries("Learning", rows)
    assert len(entries) == 2
    assert entries[0]["url"] == "https://example.com"
    assert entries[0]["title"] == "Example"
    assert entries[0]["summary"] == "A summary"
    assert entries[0]["category"] == "tool"
    assert entries[0]["notes"] == "Great resource"
    assert "learning" in entries[0]["tags"]
    assert entries[1]["category"] == "other"

def test_rows_to_entries_skips_empty_link():
    rows = [
        ["Date", "Link", "Name/Author", "Function/Summary", "Category", "Review/Notes"],
        ["2026-01-01", "", "No link", "Nothing", "tool", ""],
    ]
    entries = rows_to_entries("RAG", rows)
    assert len(entries) == 0

def test_rows_to_entries_empty_sheet():
    entries = rows_to_entries("Empty", [])
    assert entries == []

    entries2 = rows_to_entries("HeaderOnly", [["Date", "Link"]])
    assert entries2 == []


# ── merge_entries ───────────────────────────────────────────────────────────

def test_merge_dedup_by_url():
    entries = [
        {"url": "https://a.com/", "_norm": "https://a.com", "title": "A",
         "summary": "Sum", "category": "tool", "tags": ["learning"],
         "created": "2026-01-01", "notes": "Note A"},
        {"url": "https://A.COM", "_norm": "https://a.com", "title": "A dup",
         "summary": "", "category": "other", "tags": ["rag"],
         "created": "2025-06-01", "notes": ""},
    ]
    merged = merge_entries(entries)
    assert len(merged) == 1
    assert set(merged[0]["tags"]) == {"learning", "rag"}
    assert merged[0]["created"] == "2025-06-01"  # earlier wins
    assert merged[0]["notes"] == "Note A"


# ── build_resources ─────────────────────────────────────────────────────────

def test_build_resources_ids_and_shape():
    merged = [
        {"url": "https://a.com", "_norm": "https://a.com", "title": "A",
         "summary": "S", "category": "tool", "tags": ["t1"],
         "created": "2026-01-01", "notes": "N"},
    ]
    resources = build_resources(merged)
    assert len(resources) == 1
    r = resources[0]
    assert r["id"] == 1
    assert r["url"] == "https://a.com"
    assert r["notes"] == "N"
    assert "source_file" in r
    assert "_norm" not in r


def _undated(url):
    return {"url": url, "_norm": url, "title": "U", "summary": "", "category": "other",
            "tags": ["t"], "created": "", "notes": ""}


def test_build_resources_undated_row_keeps_first_seen_date():
    first_seen = {"https://old.dev": "2026-06-13"}
    r = build_resources([_undated("https://old.dev")], first_seen, today="2026-10-04")[0]
    assert r["added_at"] == "2026-06-13"   # not today's date
    assert r["date_source"] == "first_seen"


def test_build_resources_records_new_urls_as_first_seen_today():
    first_seen = {}
    r = build_resources([_undated("https://new.dev")], first_seen, today="2026-10-04")[0]
    assert r["added_at"] == "2026-10-04"
    assert first_seen == {"https://new.dev": "2026-10-04"}
    # the next day's sync keeps the original date
    again = build_resources([_undated("https://new.dev")], first_seen, today="2026-10-05")[0]
    assert again["added_at"] == "2026-10-04"


def test_build_resources_sheet_date_wins():
    row = dict(_undated("https://d.dev"), created="2026-05-23")
    r = build_resources([row], {"https://d.dev": "2026-06-13"}, today="2026-10-04")[0]
    assert r["added_at"] == "2026-05-23"
    assert r["date_source"] == "sheet"


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-v"]))


# ── Optional Tags column (filled by the capture agent / Grok) ───────────────

_HDR7 = ["Date", "Link", "Name/Author", "Function/Summary", "Category",
         "Review/Notes", "Tags"]


def test_tags_column_topic_tags_are_canonicalised():
    rows = [_HDR7, ["2026-01-01", "https://github.com/NVIDIA/SkillSpector", "SkillSpector",
                    "Scanner", "Skill Security", "", "Security, AI Security / IAM, skills"]]
    e = rows_to_entries("Security", rows)[0]
    # alias "ai security / iam" -> canonical "security"; no duplicates
    assert e["tags"].count("security") == 1
    assert "skills" in e["tags"]
    assert "ai security / iam" not in e["tags"]


def test_tags_column_kind_tags_become_kinds_not_tags():
    rows = [_HDR7, ["", "https://github.com/a/b", "a / b", "x", "Skill Security", "",
                    "repo; skill; CLI; security"]]
    e = rows_to_entries("Security", rows)[0]
    assert e["sheet_kinds"] == ["cli", "repo", "skill"]
    assert "repo" not in e["tags"] and "skill" not in e["tags"]


def test_tags_column_missing_is_fine():
    rows = [_HDR7[:6], ["", "https://x.com", "X", "x", "Guides", ""]]
    e = rows_to_entries("RAG", rows)[0]
    assert e["sheet_kinds"] == []


def test_sheet_kinds_merge_and_reach_resource():
    a = {"url": "https://a.com", "_norm": "https://a.com", "title": "A", "summary": "",
         "category": "x", "tags": ["t"], "created": "", "notes": "", "sheet_kinds": ["repo"]}
    b = dict(a, tags=["u"], sheet_kinds=["skill"])
    merged = merge_entries([a, b])
    r = build_resources(merged)[0]
    assert r["kinds"] == ["repo", "skill"]


def test_apply_kinds_keeps_sheet_kinds():
    from build_auto_tags import apply_kinds
    r = {"url": "https://example.com/post", "title": "T", "summary": "", "kinds": ["skill"]}
    apply_kinds([r])
    assert "skill" in r["kinds"]


def test_category_tag_is_canonicalised():
    # A Category that is an alias ("AI Security / IAM") must not become a
    # separate tag node next to its canonical tag ("security").
    rows = [_HDR7, ["", "https://github.com/protectai/llm-guard", "protectai / llm-guard",
                    "x", "AI Security / IAM", "", "repo, library, security"]]
    e = rows_to_entries("Security", rows)[0]
    assert e["tags"] == ["security"]
    assert e["placements"][0]["topic"] == "AI Security / IAM"   # topic keeps its label


def test_unknown_category_still_becomes_a_tag():
    rows = [_HDR7[:6], ["", "https://x.com", "X", "x", "Guides", ""]]
    e = rows_to_entries("RAG", rows)[0]
    assert "guides" in e["tags"]


# ── Stable resource ids ─────────────────────────────────────────────────────

def _m(url):
    return {"url": url, "_norm": url, "title": url, "summary": "", "category": "x",
            "tags": ["t"], "created": "", "notes": ""}


def test_ids_stay_stable_when_a_row_is_inserted_before():
    ids = {}
    first = build_resources([_m("https://a"), _m("https://b")], ids=ids)
    assert [r["id"] for r in first] == [1, 2]
    # New row added in an earlier tab: a and b keep their ids.
    second = build_resources([_m("https://new"), _m("https://a"), _m("https://b")], ids=ids)
    by_url = {r["url"]: r["id"] for r in second}
    assert by_url == {"https://a": 1, "https://b": 2, "https://new": 3}


def test_removed_url_id_is_never_reused():
    ids = {"https://a": 1, "https://gone": 2}
    out = build_resources([_m("https://a"), _m("https://c")], ids=ids)
    assert {r["url"]: r["id"] for r in out} == {"https://a": 1, "https://c": 3}
    assert ids["https://gone"] == 2


# ── Kinds: product, GitHub files, no default article over stated kinds ──────

def test_product_is_a_kind_tag():
    topics, kinds = parse_sheet_tags("product, vector-db")
    assert kinds == ["product"] and topics == ["vector-db"]


def test_github_file_link_is_not_a_repo():
    from build_auto_tags import derive_kinds
    r = {"url": "https://github.com/gravitational/teleport/blob/master/rfd/0238-x.md",
         "title": "Teleport RFD", "summary": "Design proposal"}
    assert "repo" not in derive_kinds(r)
    r2 = {"url": "https://github.com/NVIDIA/SkillSpector", "title": "x", "summary": "y"}
    assert "repo" in derive_kinds(r2)


def test_stated_kind_suppresses_default_article():
    from build_auto_tags import apply_kinds
    r = {"url": "https://app.pinecone.io/", "title": "Pinecone",
         "summary": "Managed vector database", "kinds": ["product"]}
    apply_kinds([r])
    assert r["kinds"] == ["product"]


def test_default_article_without_stated_kinds():
    from build_auto_tags import apply_kinds
    r = {"url": "https://app.pinecone.io/", "title": "Pinecone",
         "summary": "Managed vector database", "kinds": []}
    apply_kinds([r])
    assert r["kinds"] == ["article"]


def test_detected_article_still_added_with_stated_kinds():
    from build_auto_tags import apply_kinds
    r = {"url": "https://www.linkedin.com/posts/x", "title": "Post",
         "summary": "a post", "kinds": ["course"]}
    apply_kinds([r])
    assert r["kinds"] == ["article", "course"]


# ── Relations and Status columns ───────────────────────────────────────────

from sync_sheets import parse_relations, parse_status  # noqa: E402

HDR9 = ["Date", "Link", "Name/Author", "Function/Summary", "Category",
        "Review/Notes", "Tags", "Relations", "Status"]


def test_parse_relations_urls_ids_and_unknown_types():
    pairs, warn = parse_relations(
        "alternative_to: https://github.com/a/x, 41; Built-On: https://github.com/b/y;"
        " https://github.com/c/z; likes: 3")
    assert pairs == [("alternative_to", "https://github.com/a/x"), ("alternative_to", "41"),
                     ("built_on", "https://github.com/b/y")]
    assert len(warn) == 2  # a bare URL (no type) and an unknown type


def test_parse_status():
    assert parse_status("") == ("active", [])
    assert parse_status(" Deprecated ") == ("deprecated", [])
    status, warn = parse_status("dead")
    assert status == "active" and warn


def _sheet(rows):
    return merge_entries(rows_to_entries("Tools", [HDR9] + rows))


def test_relations_resolve_to_ids_and_status_is_kept():
    merged = _sheet([
        ["2026-01-01", "https://github.com/a/old", "Old", "s", "Evals", "", "",
         "superseded_by: https://github.com/a/new/; alternative_to: 99, https://nope.io",
         "deprecated"],
        ["2026-01-02", "https://github.com/a/new", "New", "s", "Evals", "", "",
         "alternative_to: https://github.com/a/new", ""],
    ])
    ids = {}
    res = build_resources(merged, {}, today="2026-01-03", ids=ids)
    old, new = res
    assert old["status"] == "deprecated" and "status" not in new
    # URL resolved through normalisation (trailing slash); unknown id and URL dropped.
    assert old["relations"] == [{"type": "superseded_by", "id": new["id"]}]
    assert "relations" not in new  # a self-relation is dropped


def test_same_url_on_two_tabs_merges_relations_and_takes_worst_status():
    a = rows_to_entries("Tools", [HDR9, ["", "https://x.io", "X", "", "Evals", "", "",
                                          "built_on: https://y.io", "deprecated"],
                                  ["", "https://y.io", "Y", "", "Evals", "", "", "", ""]])
    b = rows_to_entries("RAG", [HDR9, ["", "https://x.io", "X", "", "Retrieval", "", "",
                                        "integrates_with: https://y.io", "archived"]])
    res = build_resources(merge_entries(a + b), {}, today="2026-01-03", ids={})
    x = next(r for r in res if r["url"] == "https://x.io")
    y = next(r for r in res if r["url"] == "https://y.io")
    assert x["status"] == "archived"
    assert x["relations"] == [{"type": "built_on", "id": y["id"]},
                              {"type": "integrates_with", "id": y["id"]}]


def test_tabs_without_the_new_columns_still_sync():
    hdr6 = HDR9[:6]
    res = build_resources(merge_entries(rows_to_entries(
        "Tools", [hdr6, ["", "https://x.io", "X", "", "Evals", ""]])), {}, today="2026-01-03", ids={})
    assert "status" not in res[0] and "relations" not in res[0]


def test_every_file_the_sync_writes_is_published():
    """A file sync_sheets.main() writes but SYNC_FILES omits goes stale on main
    (quality_report.json did: it still listed deleted ids)."""
    import re
    root = Path(__file__).resolve().parent.parent
    workflow = (root / ".github" / "workflows" / "sync-sheets.yml").read_text(encoding="utf-8")
    published = set(re.search(r"SYNC_FILES: >-\n((?:    .+\n)+)", workflow).group(1).split())
    for f in ("data/resources.json", "data/graph.json", "data/quality_report.json",
              "llms.txt", "llms-full.txt"):
        assert f in published, f"{f} is written by the sync but not in SYNC_FILES"
    # The jobs hand files over as artifacts with their own path lists.
    uploads = dict(re.findall(
        r"upload-artifact@.*\n(?:.*\n)*?          name: (\S+)\n(?:.*\n)*?          path: \|\n((?:            .+\n)+)",
        workflow))
    assert {"synced", "to-publish"} <= set(uploads), set(uploads)
    for paths in (uploads["synced"], uploads["to-publish"]):
        missing = published - set(paths.split())
        assert not missing, f"{missing} in SYNC_FILES but not handed to the next job"
    src = (root / "scripts" / "sync_sheets.py").read_text(encoding="utf-8")
    assert "write_quality_report(resources" in src


# ── Use when column ────────────────────────────────────────────────────────

from sync_sheets import parse_use_when  # noqa: E402


def test_parse_use_when_splits_trims_and_dedupes():
    assert parse_use_when("") == []
    assert parse_use_when(" transcribe calls ;live captions.; Transcribe calls;; ") == [
        "transcribe calls", "live captions"]


def test_use_when_column_reaches_resources_and_merges_across_tabs():
    hdr = HDR9 + ["Use when"]
    a = rows_to_entries("Tools", [hdr, ["", "https://x.io", "X", "s", "Evals", "", "", "", "",
                                        "retry a flaky API call; back off after errors"],
                                  ["", "https://y.io", "Y", "s", "Evals", "", "", "", ""]])
    b = rows_to_entries("RAG", [hdr, ["", "https://x.io", "X", "s", "Retrieval", "", "", "", "",
                                      "Back off after errors; stop retrying after a limit"]])
    res = build_resources(merge_entries(a + b), {}, today="2026-01-03", ids={})
    x = next(r for r in res if r["url"] == "https://x.io")
    y = next(r for r in res if r["url"] == "https://y.io")
    assert x["use_when"] == ["retry a flaky API call", "back off after errors",
                             "stop retrying after a limit"]
    assert "use_when" not in y
