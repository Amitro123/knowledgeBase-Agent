#!/usr/bin/env python3
"""Unit tests for build_graph.py (resources.json -> graph.json)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from build_graph import build_graph, github_repo, normalise_topic, placements_of, slugify
from sync_sheets import build_resources, merge_entries, rows_to_entries

HEADER = ["Date", "Link", "Name/Author", "Function/Summary", "Category", "Review/Notes"]


def _ids(graph, kind):
    return {n["id"] for n in graph["nodes"] if n["type"] == kind}


def _edges(graph, kind):
    return {(e["source"], e["target"]) for e in graph["edges"] if e["type"] == kind}


# ── helpers ─────────────────────────────────────────────────────────────────

def test_slugify():
    assert slugify("Repos in github") == "repos-in-github"
    assert slugify("  ML / Tabular ") == "ml-tabular"


def test_normalise_topic_drops_empty_other_and_branch_echo():
    assert normalise_topic("", "tools") is None
    assert normalise_topic("Other", "tools") is None
    assert normalise_topic("Learning", "learning") is None
    assert normalise_topic("  Agent   Framework ", "tools") == "agent framework"


def test_placements_prefer_explicit_field():
    r = {"tags": ["zzz"], "placements": [{"branch": "Tools", "topic": "Web Framework"}]}
    assert placements_of(r) == [{"branch": "tools", "topic": "web framework"}]


def test_legacy_placements_use_known_branches():
    # merge_entries sorts tags, so the tab is not necessarily first
    r = {"tags": ["agent framework", "repos-in-github", "tools"]}
    got = placements_of(r, {"repos-in-github", "tools"})
    assert {"branch": "repos-in-github", "topic": "agent framework"} in got
    assert {"branch": "tools", "topic": None} in got


def test_legacy_placements_without_known_branches():
    assert placements_of({"tags": ["rag", "rag tutorial"]}) == [
        {"branch": "rag", "topic": "rag tutorial"}]
    assert placements_of({"tags": []}) == [{"branch": "unsorted", "topic": None}]


# ── graph shape ─────────────────────────────────────────────────────────────

def _resources():
    return [
        {"id": 1, "title": "A", "url": "https://a", "placements": [
            {"branch": "tools", "topic": "Agent Framework"}]},
        {"id": 2, "title": "B", "url": "https://b", "placements": [
            {"branch": "tools", "topic": "agent framework"},
            {"branch": "repos-in-github", "topic": "Agent Framework"}]},
        {"id": 3, "title": "C", "url": "https://c", "placements": [
            {"branch": "learning", "topic": "Learning"}]},
    ]


def test_branch_topic_resource_hierarchy():
    g = build_graph(_resources(), {"tools": "Tools", "repos-in-github": "Repos in github",
                                   "learning": "Learning", "observability": "Observability"})
    assert _ids(g, "branch") == {"branch:tools", "branch:repos-in-github",
                                 "branch:learning", "branch:observability"}
    # topics are scoped to their branch
    assert _ids(g, "topic") == {"topic:tools/agent-framework",
                                "topic:repos-in-github/agent-framework"}
    assert ("branch:tools", "topic:tools/agent-framework") in _edges(g, "HAS_TOPIC")
    assert ("topic:tools/agent-framework", "resource:2") in _edges(g, "HAS_RESOURCE")
    # topic equal to branch name -> resource hangs off the branch directly
    assert ("branch:learning", "resource:3") in _edges(g, "HAS_RESOURCE")
    # a resource on two tabs links both branches
    sources = {s for s, t in _edges(g, "HAS_RESOURCE") if t == "resource:2"}
    assert sources == {"topic:tools/agent-framework", "topic:repos-in-github/agent-framework"}


def test_counts_labels_and_empty_branches():
    g = build_graph(_resources(), {"tools": "Tools", "observability": "Observability"})
    nodes = {n["id"]: n for n in g["nodes"]}
    assert nodes["branch:tools"]["label"] == "Tools"
    assert nodes["branch:tools"]["count"] == 2
    assert nodes["branch:tools"]["topic_count"] == 1
    assert nodes["topic:tools/agent-framework"]["count"] == 2
    assert nodes["branch:observability"]["count"] == 0
    # unlabelled branch gets a readable fallback
    assert nodes["branch:repos-in-github"]["label"] == "Repos in github"
    assert nodes["resource:2"]["branches"] == ["repos-in-github", "tools"]


def test_no_duplicate_edges_and_valid_endpoints():
    res = _resources() + [{"id": 4, "title": "D", "url": "https://d", "placements": [
        {"branch": "tools", "topic": "agent framework"},
        {"branch": "tools", "topic": "Agent Framework"}]}]
    g = build_graph(res)
    keys = [(e["source"], e["target"], e["type"]) for e in g["edges"]]
    assert len(keys) == len(set(keys))
    ids = {n["id"] for n in g["nodes"]}
    assert all(e["source"] in ids and e["target"] in ids for e in g["edges"])


# ── sync integration ────────────────────────────────────────────────────────

def test_sync_records_placements_across_tabs():
    tools = rows_to_entries("Tools", [HEADER, ["", "https://x.dev", "X", "", "Agent Framework", ""]])
    repos = rows_to_entries("Repos in github", [HEADER, ["", "https://x.dev/", "X", "", "Data Parsing", ""]])
    resources = build_resources(merge_entries(tools + repos))
    assert len(resources) == 1
    assert resources[0]["placements"] == [
        {"branch": "tools", "topic": "Agent Framework"},
        {"branch": "repos-in-github", "topic": "Data Parsing"},
    ]
    g = build_graph(resources, {"tools": "Tools", "repos-in-github": "Repos in github"})
    assert _ids(g, "topic") == {"topic:tools/agent-framework", "topic:repos-in-github/data-parsing"}


def test_sync_does_not_repeat_tab_as_category_tag():
    entries = rows_to_entries("Learning", [HEADER, ["", "https://l.dev", "L", "", "Learning", ""]])
    assert entries[0]["tags"] == ["learning"]


# ── GitHub detection ────────────────────────────────────────────────────────

def test_github_repo_from_url():
    assert github_repo("https://github.com/microsoft/rag-time") == "microsoft/rag-time"
    assert github_repo("https://www.github.com/a/b.git") == "a/b"
    assert github_repo("https://github.com/gravitational/teleport/blob/master/rfd/x.md") == "gravitational/teleport"
    assert github_repo("https://github.com/x/y#readme") == "x/y"


def test_github_repo_rejects_non_repos():
    for url in ("https://github.com/topics/rag", "https://github.com/onlyowner",
                "https://gist.github.com/a/b", "https://microsoft.github.io/x/y",
                "https://example.com/a/b", "", None):
        assert github_repo(url) is None


def test_resource_nodes_carry_github_repo():
    g = build_graph([{"id": 1, "url": "https://github.com/o/r", "placements": [{"branch": "tools", "topic": None}]},
                     {"id": 2, "url": "https://o.dev", "placements": [{"branch": "tools", "topic": None}]}])
    nodes = {n["id"]: n for n in g["nodes"]}
    assert nodes["resource:1"]["github_repo"] == "o/r"
    assert nodes["resource:2"]["github_repo"] is None


def test_relation_edges_and_status():
    resources = [
        {"id": 1, "url": "https://a.io", "title": "A", "tags": [], "status": "deprecated",
         "relations": [{"type": "superseded_by", "id": 2}, {"type": "built_on", "id": 77}],
         "placements": [{"branch": "tools", "topic": "Evals"}]},
        {"id": 2, "url": "https://b.io", "title": "B", "tags": [],
         "placements": [{"branch": "tools", "topic": "Evals"}]},
    ]
    g = build_graph(resources)
    rel_edges = [e for e in g["edges"] if e["source"] == "resource:1" and e["target"].startswith("resource:")]
    assert rel_edges == [{"source": "resource:1", "target": "resource:2", "type": "SUPERSEDED_BY"}]
    assert "SUPERSEDED_BY" in g["edge_types"]
    nodes = {n["id"]: n for n in g["nodes"]}
    assert nodes["resource:1"]["status"] == "deprecated" and "status" not in nodes["resource:2"]
    # Relations are not tree edges: topic counts are unchanged.
    assert nodes["topic:tools/evals"]["count"] == 2


def test_graph_is_identical_across_processes():
    """Edge order must not depend on string-hash randomisation: an unstable
    order made every sync commit a reordered graph.json and changed the
    member titles each concept embedding is built from."""
    import hashlib
    import os
    import subprocess
    code = (
        "import json, sys; sys.path.insert(0, 'scripts');"
        "from build_graph import build_graph;"
        "g = build_graph(json.load(open('data/resources.json')), generated_at='x');"
        "print(json.dumps(g))"
    )
    root = Path(__file__).resolve().parent.parent
    outs = set()
    for seed in ("1", "2", "3"):
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONDONTWRITEBYTECODE": "1"}
        out = subprocess.run([sys.executable, "-c", code], cwd=root, env=env,
                             capture_output=True, text=True, check=True).stdout
        outs.add(hashlib.sha256(out.encode()).hexdigest())
    assert len(outs) == 1


def test_write_graph_keeps_timestamp_when_content_is_unchanged(tmp_path):
    from build_graph import write_graph
    path = tmp_path / "graph.json"
    resources = [{"id": 1, "url": "https://a.io", "title": "A", "tags": ["x"],
                  "placements": [{"branch": "tools", "topic": "T"}]}]
    first = write_graph(resources, path)
    before = path.read_bytes()
    second = write_graph(resources, path)
    assert second["generated_at"] == first["generated_at"]
    assert path.read_bytes() == before            # byte-identical: nothing to commit
    resources[0]["title"] = "A2"
    import json as _json
    old = _json.loads(before)
    old["generated_at"] = "2000-01-01T00:00:00+00:00"
    path.write_text(_json.dumps(old))
    third = write_graph(resources, path)
    assert third["generated_at"] != "2000-01-01T00:00:00+00:00"  # content changed


def test_tab_definitions_add_about_to_branches_and_topics():
    from build_graph import build_graph
    defs = {"security": {"name": "Security", "about": "Security of AI agents.",
                         "categories": {"code & supply chain": "Scanning code."}}}
    res = [{"id": 1, "title": "x", "url": "https://x.io", "tags": [],
            "placements": [{"branch": "security", "topic": "Code & Supply Chain"},
                           {"branch": "trends", "topic": "news"}]}]
    g = build_graph(res, {"Security": "Security", "Trends": "Trends"}, tab_definitions=defs)
    nodes = {n["id"]: n for n in g["nodes"]}
    assert nodes["branch:security"]["about"] == "Security of AI agents."
    assert nodes["topic:security/code-&-supply-chain"]["about"] == "Scanning code."
    assert "about" not in nodes["branch:trends"]


def test_tabs_json_is_a_valid_closed_list():
    import json
    from build_graph import TABS_FILE, slugify
    tabs = json.loads(TABS_FILE.read_text(encoding="utf-8"))["tabs"]
    assert len({slugify(t["name"]) for t in tabs}) == len(tabs)
    for t in tabs:
        assert t["about"] and t["categories"]
        tab_words = {w.lower() for w in t["name"].replace("&", " ").split()}
        for c in t["categories"]:
            assert c["about"], c["name"]
            # A Category repeating its tab's word makes every query with that
            # word match the whole Category ("Agent Security" outranked a
            # resource matching both words of "skill security").
            assert not tab_words & {w.lower() for w in c["name"].replace("&", " ").split()}, c["name"]


def test_readme_tab_table_matches_tabs_json():
    """README's tab table is a copy of data/tabs.json: keep them in step."""
    import json
    import re
    root = Path(__file__).resolve().parent.parent
    tabs = json.loads((root / "data" / "tabs.json").read_text(encoding="utf-8"))["tabs"]
    readme = (root / "README.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| \*\*(.+?)\*\* \| (.+?) \| (.+?) \|$", readme, re.M)
    assert [(n, a, c.split(" · ")) for n, a, c in rows] == [
        (t["name"], t["about"], [c["name"] for c in t["categories"]]) for t in tabs]
