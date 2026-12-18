#!/usr/bin/env python3
"""
build_llms_txt.py — Generate llms.txt and llms-full.txt from the knowledge base.

Follows the llmstxt.org convention so AI agents can discover and consume the
knowledge base without an MCP server.  Called by sync_sheets.py after the
graph is written; can also run standalone.

Output files are written to the repository root (next to index.html) so
GitHub Pages serves them at the site root.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RESOURCES_FILE = REPO_ROOT / "data" / "resources.json"
GRAPH_FILE = REPO_ROOT / "data" / "graph.json"
LLMS_TXT_FILE = REPO_ROOT / "llms.txt"
LLMS_FULL_TXT_FILE = REPO_ROOT / "llms-full.txt"

SITE_URL = "https://amitro123.github.io/knowledgeBase-Agent/"
RAW_BASE = "https://raw.githubusercontent.com/Amitro123/knowledgeBase-Agent/main"
RESOURCES_RAW_URL = f"{RAW_BASE}/data/resources.json"
GRAPH_RAW_URL = f"{RAW_BASE}/data/graph.json"


def _load_graph(path: Path = GRAPH_FILE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_resources(path: Path = RESOURCES_FILE) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def _branches_from_graph(graph: dict) -> list[dict]:
    """Return branch nodes sorted by resource count descending."""
    branches = [n for n in graph.get("nodes", []) if n.get("type") == "branch"]
    branches.sort(key=lambda b: (-b.get("count", 0), b.get("slug", "")))
    return branches


def _topics_for_branch(graph: dict, branch_id: str) -> list[dict]:
    """Return topic nodes under a branch, sorted by count descending."""
    topic_ids = {
        e["target"]
        for e in graph.get("edges", [])
        if e["source"] == branch_id and e["type"] == "HAS_TOPIC"
    }
    topics = [n for n in graph.get("nodes", []) if n["id"] in topic_ids]
    topics.sort(key=lambda t: (-t.get("count", 0), t.get("label", "")))
    return topics


def build_llms_txt(resources: list[dict], graph: dict) -> str:
    """Generate the llms.txt content string."""
    lines: list[str] = []
    lines.append("# Amit's AI Knowledge Base")
    lines.append("")
    lines.append(
        "> A curated collection of AI/ML resources — tools, repos, research, "
        "tutorials, and references — organised by branch (domain) and topic. "
        "Synced automatically from a Google Sheet every 30 minutes. "
        f"{len(resources)} resources across "
        f"{sum(1 for n in graph.get('nodes', []) if n.get('type') == 'branch')} branches."
    )
    lines.append("")

    lines.append("## Links")
    lines.append("")
    lines.append(f"- [Interactive graph (GitHub Pages)]({SITE_URL})")
    lines.append(f"- [resources.json (all resources)]({RESOURCES_RAW_URL})")
    lines.append(f"- [graph.json (branch/topic/resource graph)]({GRAPH_RAW_URL})")
    lines.append(f"- [llms-full.txt (every resource listed)]({SITE_URL}llms-full.txt)")
    lines.append("")

    lines.append("## Branches and Topics")
    lines.append("")
    branches = _branches_from_graph(graph)
    for branch in branches:
        bid = branch["id"]
        label = branch.get("label", branch.get("slug", ""))
        count = branch.get("count", 0)
        lines.append(f"### {label} ({count} resources)")
        topics = _topics_for_branch(graph, bid)
        if topics:
            for topic in topics:
                tcount = topic.get("count", 0)
                lines.append(f"- {topic['label']} ({tcount})")
        else:
            lines.append("- (no topics yet)")
        lines.append("")

    return "\n".join(lines)


def _oneline_summary(text: str, max_len: int = 120) -> str:
    """Collapse whitespace and truncate to one line."""
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1] + "…"


def build_llms_full_txt(resources: list[dict], graph: dict) -> str:
    """Generate llms-full.txt: every resource grouped by branch/topic."""
    lines: list[str] = []
    lines.append("# Amit's AI Knowledge Base — Full Resource Listing")
    lines.append("")
    lines.append(
        f"> {len(resources)} resources. "
        "Each entry: title — url — one-line summary."
    )
    lines.append("")

    branches = _branches_from_graph(graph)
    branch_ids = {b["id"] for b in branches}
    nodes_by_id = {n["id"]: n for n in graph.get("nodes", [])}
    edges = graph.get("edges", [])

    topic_resources: dict[str, list[str]] = {}
    branch_direct_resources: dict[str, list[str]] = {}
    for e in edges:
        if e["type"] == "HAS_RESOURCE":
            src = e["source"]
            if src.startswith("topic:"):
                topic_resources.setdefault(src, []).append(e["target"])
            elif src in branch_ids:
                branch_direct_resources.setdefault(src, []).append(e["target"])

    for branch in branches:
        bid = branch["id"]
        label = branch.get("label", branch.get("slug", ""))
        lines.append(f"## {label}")
        lines.append("")
        topics = _topics_for_branch(graph, bid)

        for topic in topics:
            tid = topic["id"]
            lines.append(f"### {topic['label']}")
            lines.append("")
            for rid in topic_resources.get(tid, []):
                rnode = nodes_by_id.get(rid)
                if rnode:
                    title = rnode.get("label", "")
                    url = rnode.get("url", "")
                    summary = _oneline_summary(rnode.get("summary", "") or "")
                    if summary:
                        lines.append(f"- {title} — {url} — {summary}")
                    else:
                        lines.append(f"- {title} — {url}")
            lines.append("")

        direct = branch_direct_resources.get(bid, [])
        if direct:
            lines.append(f"### (uncategorised)")
            lines.append("")
            for rid in direct:
                rnode = nodes_by_id.get(rid)
                if rnode:
                    title = rnode.get("label", "")
                    url = rnode.get("url", "")
                    summary = _oneline_summary(rnode.get("summary", "") or "")
                    if summary:
                        lines.append(f"- {title} — {url} — {summary}")
                    else:
                        lines.append(f"- {title} — {url}")
            lines.append("")

    return "\n".join(lines)


def write_llms_txt(resources: list[dict], graph: dict,
                   llms_path: Path = LLMS_TXT_FILE,
                   llms_full_path: Path = LLMS_FULL_TXT_FILE) -> tuple[str, str]:
    """Write both files and return their contents."""
    llms = build_llms_txt(resources, graph)
    llms_full = build_llms_full_txt(resources, graph)
    llms_path.parent.mkdir(parents=True, exist_ok=True)
    llms_path.write_text(llms, encoding="utf-8")
    llms_full_path.parent.mkdir(parents=True, exist_ok=True)
    llms_full_path.write_text(llms_full, encoding="utf-8")
    return llms, llms_full


def main() -> None:
    if not RESOURCES_FILE.exists():
        print(f"ERROR: {RESOURCES_FILE} not found", file=sys.stderr)
        sys.exit(1)
    if not GRAPH_FILE.exists():
        print(f"ERROR: {GRAPH_FILE} not found", file=sys.stderr)
        sys.exit(1)
    resources = _load_resources()
    graph = _load_graph()
    llms, llms_full = write_llms_txt(resources, graph)
    print(f"Wrote {LLMS_TXT_FILE} ({len(llms)} bytes)")
    print(f"Wrote {LLMS_FULL_TXT_FILE} ({len(llms_full)} bytes)")


if __name__ == "__main__":
    main()
