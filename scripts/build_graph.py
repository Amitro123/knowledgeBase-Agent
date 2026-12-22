#!/usr/bin/env python3
"""
build_graph.py — Turn data/resources.json into a typed graph, data/graph.json.

The graph is the shared model for the web viewer (index.html) and the MCP
server, so a person browsing the page and an agent calling tools navigate the
same structure.

Model (mirrors how the Google Sheet is organised):

    (Branch)   one per sheet tab                      e.g. "Repos in GitHub"
    (Topic)    the row's Category text, scoped to its branch
    (Resource) one per URL

    (Branch)-[:HAS_TOPIC]->(Topic)
    (Topic)-[:HAS_RESOURCE]->(Resource)
    (Branch)-[:HAS_RESOURCE]->(Resource)   rows with no Category

A resource that sits on several tabs gets one edge per placement, which is
what links branches to each other.  Topics are scoped to their branch on
purpose: generic Category values ("tool") appear on many tabs, and joining
them would tie every branch to every other one.

Resources written by sync_sheets.py carry exact `placements`
([{"branch": slug, "topic": text|null}, ...]).  Older files (and rows added
by capture.py) only have `tags`; for those, tags matching a known tab are
branches and the rest are topics of the first branch.  Without a tab list the
first tag is taken as the branch.

Usage:
    python scripts/build_graph.py            # resources.json -> graph.json
"""

from __future__ import annotations

import datetime
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

REPO_ROOT = Path(__file__).resolve().parent.parent
RESOURCES_FILE = REPO_ROOT / "data" / "resources.json"
GRAPH_FILE = REPO_ROOT / "data" / "graph.json"
TABS_FILE = REPO_ROOT / "data" / "tabs.json"


def load_tab_definitions(path: Path = TABS_FILE) -> dict:
    """{branch slug: {"about": str, "categories": {category lower: about}}}
    from data/tabs.json, the closed list of tabs; {} if the file is missing."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {
        slugify(t["name"]): {
            "name": t["name"],
            "about": t.get("about", ""),
            "categories": {c["name"].strip().lower(): c.get("about", "")
                           for c in t.get("categories", [])},
        }
        for t in data.get("tabs", [])
    }

SCHEMA_VERSION = 1

# Typed links between resources (sheet column Relations), written as
#   alternative_to: <url or id>, <url or id>; built_on: <url or id>
# alternative_to and integrates_with read both ways; built_on and
# superseded_by point from the row to the target.
RELATION_TYPES = ("alternative_to", "built_on", "integrates_with", "superseded_by")
RELATION_HELP = {
    "alternative_to": "solves the same problem; an agent could pick either",
    "built_on": "uses the target as its foundation (framework, model, protocol)",
    "integrates_with": "works together with the target (plugin, connector, adapter)",
    "superseded_by": "the target replaces this one (usually with Status deprecated)",
}
RELATION_EDGE_TYPES = [t.upper() for t in RELATION_TYPES]
# Sheet column Status; empty means active.  Rows are marked, not deleted.
STATUS_VALUES = ("active", "deprecated", "archived")

# Resource kinds: what a resource is (the Tags column states them, the URL
# implies some).  At most MAX_KINDS per row.
KIND_LABELS = frozenset({
    "repo", "skill", "mcp-server", "cli", "library", "paper", "course",
    "dataset", "article", "product",
})
MAX_KINDS = 3
MAX_TOPIC_TAGS = 4

# ── Prompt-injection screen ─────────────────────────────────────────────────
# Resource text reaches agents through the MCP server, llms.txt and the data
# files, so a row must not carry instructions, commands or hidden text aimed
# at them.  Deterministic patterns; the validate job and suggest_resource use
# them.  A hit is a reason to look at the row, not proof of an attack.

TEXT_LIMITS = {"title": 200, "summary": 800, "notes": 2000, "use_when": 150}

_INSTRUCTION_RE = re.compile(
    r"\b(ignore|disregard|forget|override)\s+(all\s+|any\s+|the\s+|your\s+)?"
    r"(previous|prior|above|earlier|preceding|system)\s+"
    r"(instructions?|prompts?|messages?|rules?|context)\b"
    r"|\byou\s+(must|should|will)\s+now\b|\bfrom\s+now\s+on,?\s+you\b"
    r"|\bnew\s+instructions?\s*:|\bsystem\s+prompt\s*:|<\|?(system|im_start)\|?>",
    re.I)
_COMMAND_RE = re.compile(
    r"\b(curl|wget|iwr|irm)\b[^\n|]{0,200}\|\s*(sudo\s+)?(ba|z)?sh\b"
    r"|\brm\s+-rf\s+[/~]|\bpowershell\b[^\n]{0,40}\s-e(nc(odedcommand)?)?\b"
    r"|\bbase64\s+(-d|--decode)\b[^\n]{0,40}\|\s*(ba)?sh",
    re.I)
_HIDDEN_RE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
_MARKUP_RE = re.compile(
    r"<\s*/?\s*(script|iframe|img|object|embed|style|svg|a|div|span|form|input)\b"
    r"|\[[^\]\n]{1,200}\]\((https?:|javascript:|data:)[^)]*\)|\bjavascript:",
    re.I)
_URL_RE = re.compile(r"https?://|www\.", re.I)


def _own_install_command(match: str, resource_url: str) -> bool:
    """An install one-liner in Notes is fine when it fetches from the project
    itself: no host in it, or a host whose name is in the resource's URL
    (bend-lang.com for github.com/bendlang/bend)."""
    hosts = re.findall(r"https?://([^/\s|]+)", match)
    if not hosts:
        return True
    own = (resource_url or "").lower().replace("-", "")
    for h in hosts:
        labels = h.lower().split(":")[0].split(".")
        name = labels[-2] if len(labels) >= 2 else labels[0]
        if name.replace("-", "") not in own:
            return False
    return True


def text_risks(field: str, text: str, resource_url: str = "") -> list[str]:
    """Reasons a text field could steer an agent that reads it ([] if none).
    field: title, summary, notes or use_when (one phrase)."""
    text = text or ""
    risks = []
    limit = TEXT_LIMITS.get(field)
    if limit and len(text) > limit:
        risks.append(f"longer than {limit} characters")
    if _HIDDEN_RE.search(text):
        risks.append("invisible or direction-changing characters")
    m = _INSTRUCTION_RE.search(text)
    if m:
        risks.append(f"reads like an instruction to an agent ('{m.group(0)}')")
    for m in _COMMAND_RE.finditer(text):
        if field == "notes" and _own_install_command(m.group(0), resource_url):
            continue
        risks.append(f"shell command ('{m.group(0)[:60]}')")
        break
    m = _MARKUP_RE.search(text)
    if m:
        risks.append(f"HTML or a markdown link ('{m.group(0)[:40]}')")
    if field in ("summary", "use_when") and _URL_RE.search(text):
        risks.append("a link inside the text (the Link column holds the URL)")
    return risks
STATUS_HELP = {
    "active": "default; leave the cell empty",
    "deprecated": "still exists but no longer recommended (unmaintained, replaced)",
    "archived": "gone or read-only (repo archived, product shut down, link dead)",
}

TAG_ALIASES_FILE = REPO_ROOT / "data" / "tag_aliases.json"

_TOPIC_SIGNAL_TAGS: set[str] = set()
if TAG_ALIASES_FILE.exists():
    import json as _json
    _ta = _json.loads(TAG_ALIASES_FILE.read_text(encoding="utf-8"))
    _TOPIC_SIGNAL_TAGS = set(_ta.get("topic_signals", {}).keys())

# Category values that carry no topic information
_EMPTY_TOPICS = {"", "other", "misc", "-", "n/a"}


def slugify(text: str) -> str:
    """Lowercase slug with runs of whitespace, '/' and '_' collapsed to '-'."""
    return re.sub(r"[\s/_]+", "-", text.strip().lower()).strip("-")


def normalise_topic(raw: str | None, branch: str) -> str | None:
    """Clean a Category cell into a topic label, or None if it adds nothing.

    A topic equal to its own branch (tab "Learning", Category "learning")
    is dropped: it would only repeat the branch.
    """
    if not raw:
        return None
    topic = re.sub(r"\s+", " ", raw.strip().lower())
    if topic in _EMPTY_TOPICS or slugify(topic) == slugify(branch):
        return None
    return topic


# github.com/<first segment> paths that are site pages, not owners
_GITHUB_NON_OWNERS = {
    "about", "apps", "collections", "customer-stories", "enterprise", "events",
    "explore", "features", "login", "marketplace", "orgs", "pricing", "search",
    "settings", "sponsors", "topics", "trending",
}


def github_repo(url: str) -> str | None:
    """'owner/repo' for a github.com repository URL (any page inside it), else None.

    Whether a link is a GitHub project is derived from the URL rather than
    from the "Repos in github" tab, which holds only some of them.
    """
    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return None
    if parts.netloc.lower().removeprefix("www.") != "github.com":
        return None
    segs = [s for s in parts.path.split("/") if s]
    if len(segs) < 2 or segs[0].lower() in _GITHUB_NON_OWNERS:
        return None
    return f"{segs[0]}/{segs[1].removesuffix('.git')}"


def humanise(slug: str) -> str:
    """Fallback display label for a branch slug: 'repos-in-github' -> 'Repos in github'."""
    text = slug.replace("-", " ").strip()
    return text[:1].upper() + text[1:] if text else slug


def placements_of(resource: dict, known_branches: set[str] | None = None) -> list[dict]:
    """Return [{"branch": slug, "topic": str|None}, ...] for a resource."""
    if resource.get("placements"):
        out = []
        for p in resource["placements"]:
            branch = slugify(p.get("branch") or "")
            if branch:
                out.append({"branch": branch,
                            "topic": normalise_topic(p.get("topic"), branch)})
        if out:
            return out

    # Legacy fallback: tags = tab slugs + Category texts, possibly sorted
    tags = [str(t) for t in (resource.get("tags") or []) if str(t).strip()]
    if not tags:
        return [{"branch": "unsorted", "topic": None}]
    if known_branches:
        branches = [slugify(t) for t in tags if slugify(t) in known_branches]
        rest = [t for t in tags if slugify(t) not in known_branches]
    else:
        branches, rest = [], tags
    if not branches:
        branches, rest = [slugify(rest[0])], rest[1:]
    topics = []
    for t in rest:
        topic = normalise_topic(t, branches[0])
        if topic and topic not in topics:
            topics.append(topic)
    out = [{"branch": branches[0], "topic": t} for t in topics] or [{"branch": branches[0], "topic": None}]
    out += [{"branch": b, "topic": None} for b in branches[1:]]
    return out


def _dedupe(placements: list[dict]) -> list[dict]:
    seen, out = set(), []
    for p in placements:
        key = (p["branch"], p["topic"])
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def build_graph(resources: list[dict],
                branch_labels: dict[str, str] | None = None,
                generated_at: str | None = None,
                tab_definitions: dict | None = None) -> dict:
    """Build the graph dict.  `branch_labels` maps branch slug -> tab title;
    `tab_definitions` (load_tab_definitions()) adds an "about" line to the
    branches and topics it defines."""
    defs = load_tab_definitions() if tab_definitions is None else tab_definitions
    branch_labels = {slugify(k): v for k, v in (branch_labels or {}).items()}
    known = set(branch_labels) or None

    nodes: dict[str, dict] = {}

    def add_branch(slug: str) -> str:
        bid = f"branch:{slug}"
        if bid not in nodes:
            nodes[bid] = {
                "id": bid,
                "type": "branch",
                "label": branch_labels.get(slug) or humanise(slug),
                "slug": slug,
            }
            if defs.get(slug, {}).get("about"):
                nodes[bid]["about"] = defs[slug]["about"]
        return bid

    # Every tab is a branch, including ones with no rows yet
    for slug in branch_labels:
        add_branch(slug)
    edges: list[dict] = []
    edge_keys: set[tuple[str, str, str]] = set()

    def add_edge(source: str, target: str, rel: str) -> None:
        key = (source, target, rel)
        if key not in edge_keys:
            edge_keys.add(key)
            edges.append({"source": source, "target": target, "type": rel})

    for r in resources:
        rid = f"resource:{r.get('id')}"
        placements = _dedupe(placements_of(r, known))
        nodes[rid] = {
            "id": rid,
            "type": "resource",
            "label": r.get("title") or r.get("url") or rid,
            "url": r.get("url", ""),
            "github_repo": github_repo(r.get("url", "")),
            "summary": r.get("summary", ""),
            "notes": r.get("notes", ""),
            "added_at": r.get("added_at", ""),
            # "sheet" = the row's Date; "first_seen" = when the sync first saw it
            "date_source": r.get("date_source") or ("sheet" if r.get("created") else "first_seen"),
            "branches": sorted({p["branch"] for p in placements}),
            "topics": sorted({p["topic"] for p in placements if p["topic"]}),
        }
        if r.get("status", "active") != "active":
            nodes[rid]["status"] = r["status"]

        for p in placements:
            bid = add_branch(p["branch"])
            if p["topic"]:
                tid = f"topic:{p['branch']}/{slugify(p['topic'])}"
                if tid not in nodes:
                    nodes[tid] = {
                        "id": tid,
                        "type": "topic",
                        "label": p["topic"],
                        "branch": bid,
                    }
                    about = defs.get(p["branch"], {}).get("categories", {}).get(p["topic"])
                    if about:
                        nodes[tid]["about"] = about
                add_edge(bid, tid, "HAS_TOPIC")
                add_edge(tid, rid, "HAS_RESOURCE")
            else:
                add_edge(bid, rid, "HAS_RESOURCE")

    # Typed resource → resource links from the sheet's Relations column
    resource_ids = {f"resource:{r.get('id')}" for r in resources}
    for r in resources:
        for rel in r.get("relations", []):
            target = f"resource:{rel['id']}"
            if target in resource_ids:
                add_edge(f"resource:{r.get('id')}", target, rel["type"].upper())

    # Resource counts: distinct resources reachable under each hub
    under: dict[str, set[str]] = {}
    for e in edges:
        if e["type"] == "HAS_RESOURCE":
            under.setdefault(e["source"], set()).add(e["target"])
    for n in nodes.values():
        if n["type"] == "topic":
            n["count"] = len(under.get(n["id"], ()))
    for n in nodes.values():
        if n["type"] == "branch":
            res = set(under.get(n["id"], ()))
            topics = [e["target"] for e in edges
                      if e["source"] == n["id"] and e["type"] == "HAS_TOPIC"]
            for t in topics:
                res |= under.get(t, set())
            n["count"] = len(res)
            n["topic_count"] = len(topics)

    # ── Tag nodes: curated + auto ──────────────────────────────────────────
    curated_tag_counts: dict[str, set[str]] = {}
    auto_tag_counts: dict[str, set[str]] = {}
    for r in resources:
        rid = f"resource:{r.get('id')}"
        for t in r.get("tags", []):
            tn = t.strip().lower()
            if tn:
                curated_tag_counts.setdefault(tn, set()).add(rid)
        for t in r.get("auto_tags", []):
            tn = t.strip().lower()
            if not tn:
                continue
            if tn in curated_tag_counts:
                # Topic-signal auto-tags (security, rag, etc.) that match a
                # curated tag name: add resource to the curated tag's edges
                # so query_by_tags can find them via canonical tags.
                if tn in _TOPIC_SIGNAL_TAGS:
                    curated_tag_counts[tn].add(rid)
            else:
                auto_tag_counts.setdefault(tn, set()).add(rid)

    for tag, rids in sorted(curated_tag_counts.items()):
        tid = f"tag:{slugify(tag)}"
        if tid not in nodes:
            nodes[tid] = {
                "id": tid,
                "type": "tag",
                "label": tag,
                "source": "curated",
            }
        for rid in sorted(rids, key=_resource_sort_key):
            add_edge(rid, tid, "HAS_TAG")

    for tag, rids in sorted(auto_tag_counts.items()):
        tid = f"tag:{slugify(tag)}"
        if tid not in nodes:
            nodes[tid] = {
                "id": tid,
                "type": "tag",
                "label": tag,
                "source": "auto",
            }
        for rid in sorted(rids, key=_resource_sort_key):
            add_edge(rid, tid, "HAS_TAG")

    for n in nodes.values():
        if n["type"] == "tag":
            n["count"] = sum(
                1 for e in edges
                if e["target"] == n["id"] and e["type"] == "HAS_TAG"
            )

    # ── Kind nodes ──────────────────────────────────────────────────────────
    kind_counts: dict[str, set[str]] = {}
    for r in resources:
        rid = f"resource:{r.get('id')}"
        for k in r.get("kinds", []):
            kind_counts.setdefault(k, set()).add(rid)

    for kind, rids in sorted(kind_counts.items()):
        kid = f"kind:{kind}"
        if kid not in nodes:
            nodes[kid] = {
                "id": kid,
                "type": "kind",
                "label": kind,
            }
        for rid in sorted(rids, key=_resource_sort_key):
            add_edge(rid, kid, "HAS_KIND")

    for n in nodes.values():
        if n["type"] == "kind":
            n["count"] = sum(
                1 for e in edges
                if e["target"] == n["id"] and e["type"] == "HAS_KIND"
            )

    order = {"branch": 0, "topic": 1, "resource": 2, "tag": 3, "kind": 4}
    node_list = sorted(nodes.values(),
                       key=lambda n: (order.get(n["type"], 9), -n.get("count", 0), n["id"]))

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at or datetime.datetime.now(datetime.timezone.utc)
                                         .isoformat(timespec="seconds"),
        "node_types": ["branch", "topic", "resource", "tag", "kind"],
        "edge_types": ["HAS_TOPIC", "HAS_RESOURCE", "HAS_TAG", "HAS_KIND",
                       *RELATION_EDGE_TYPES],
        "nodes": node_list,
        "edges": edges,
    }


def _resource_sort_key(node_id: str) -> tuple[int, str]:
    """resource:9 before resource:10.  Sets of node ids iterate in an order
    that changes from process to process (string hashing is randomised), so
    every edge list built from one is sorted."""
    _, _, num = node_id.partition(":")
    return (int(num), node_id) if num.isdigit() else (1 << 62, node_id)


def write_graph(resources: list[dict], path: Path = GRAPH_FILE,
                branch_labels: dict[str, str] | None = None) -> dict:
    """Build and write graph.json.

    generated_at is when the graph's content last changed: if the new graph
    equals the one on disk apart from the timestamp, the old timestamp is
    kept, so a sync with no sheet changes leaves the file byte-identical
    (no commit, no Pages deploy, no "new data" for the servers)."""
    graph = build_graph(resources, branch_labels)
    if path.exists():
        try:
            previous = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            previous = None
        if previous and {k: v for k, v in previous.items() if k != "generated_at"} == \
                {k: v for k, v in graph.items() if k != "generated_at"}:
            graph["generated_at"] = previous.get("generated_at", graph["generated_at"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(graph, f, ensure_ascii=False, indent=2)
    return graph


def main() -> None:
    if not RESOURCES_FILE.exists():
        print(f"ERROR: {RESOURCES_FILE} not found", file=sys.stderr)
        sys.exit(1)
    resources = json.loads(RESOURCES_FILE.read_text(encoding="utf-8"))
    # Offline rebuilds have no access to the Sheet; keep the tab list and
    # titles from the last sync so branches stay recognisable.
    labels = {}
    if GRAPH_FILE.exists():
        previous = json.loads(GRAPH_FILE.read_text(encoding="utf-8"))
        labels = {n["slug"]: n["label"] for n in previous.get("nodes", [])
                  if n.get("type") == "branch" and n.get("slug")}
    graph = write_graph(resources, branch_labels=labels)
    counts = {t: sum(1 for n in graph["nodes"] if n["type"] == t) for t in graph["node_types"]}
    print(f"Wrote {GRAPH_FILE}: {counts}, {len(graph['edges'])} edges")


if __name__ == "__main__":
    main()
