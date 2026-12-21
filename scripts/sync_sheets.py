#!/usr/bin/env python3
"""
sync_sheets.py — Full-rebuild sync from Google Sheets → data/resources.json.

Google Sheets is the source of truth.  Each tab in the spreadsheet becomes a
tag on every resource that lives in that tab.  Deduplication is by normalised
URL; when the same URL appears on multiple tabs or rows the *earliest* Date
wins and tags are merged.

Rows without a Date get `added_at` from data/first_seen.json — the day the
sync first saw that URL — instead of today's date, which the full rebuild
would otherwise stamp on them every run. `date_source` says which one it is.

Each resource also records its `placements` — the (tab, Category text) pairs
it came from — and the run writes data/graph.json (see build_graph.py), the
branch/topic graph shared by the web viewer and the MCP server.

Required environment:
    GOOGLE_SERVICE_ACCOUNT_JSON — the raw JSON string of a Google Cloud
                                  service-account key that has Viewer access
                                  to the spreadsheet.

Optional environment:
    SPREADSHEET_ID — override the default spreadsheet id.
"""

import json
import os
import re
import sys
import datetime
from pathlib import Path
from urllib.parse import urldefrag, urlsplit, urlunsplit

from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build

from build_auto_tags import (KIND_LABELS, apply_auto_tags, apply_kinds, canonical_tag,
                             write_quality_report)
from build_graph import RELATION_TYPES, STATUS_VALUES, write_graph
from build_llms_txt import write_llms_txt
from build_capture_vocab import write_capture_vocab

# ── Config ──────────────────────────────────────────────────────────────────

SPREADSHEET_ID = os.environ.get(
    "SPREADSHEET_ID",
    "1wWktmD3QEHIlV9ct_NH_i0UQ5ceyxMrMTTidihBmoSU",
)

SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]

REPO_ROOT = Path(__file__).resolve().parent.parent
RESOURCES_FILE = REPO_ROOT / "data" / "resources.json"
FIRST_SEEN_FILE = REPO_ROOT / "data" / "first_seen.json"
# Normalised URL -> resource id.  Ids are part of the public interface
# (get_resource(id), "resource:N", citations), so a URL keeps its id forever
# and ids of removed URLs are never reused.
RESOURCE_IDS_FILE = REPO_ROOT / "data" / "resource_ids.json"

EXPECTED_HEADERS = ["Date", "Link", "Name/Author", "Function/Summary",
                    "Category", "Review/Notes"]
# Optional 7th column, filled by the capture agent from a closed vocabulary
# (skills/knowledgebase-capture/references/vocabulary.md).  Tabs without it keep working.
OPTIONAL_HEADERS = ["Tags", "Relations", "Status", "Use when"]

# RELATION_TYPES / STATUS_VALUES live in build_graph.py (no dependencies), so
# the capture vocabulary and the server share one definition.
_STATUS_RANK = {s: i for i, s in enumerate(STATUS_VALUES)}


def parse_relations(cell: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Parse a Relations cell into ([(type, target)], warnings).
    Targets stay raw (URL or id) until ids are known."""
    pairs: list[tuple[str, str]] = []
    warnings: list[str] = []
    for chunk in (cell or "").split(";"):
        if not chunk.strip():
            continue
        rel, sep, targets = chunk.partition(":")
        rel = rel.strip().lower().replace("-", "_").replace(" ", "_")
        # "https://..." has a colon too: a chunk without a known type before
        # the first colon is reported, not guessed.
        if not sep or rel not in RELATION_TYPES:
            warnings.append(f"unknown relation '{chunk.strip()}' "
                            f"(use {', '.join(RELATION_TYPES)})")
            continue
        for t in targets.split(","):
            t = t.strip()
            if t and (rel, t) not in pairs:
                pairs.append((rel, t))
    return pairs, warnings


def parse_status(cell: str) -> tuple[str, list[str]]:
    s = (cell or "").strip().lower()
    if not s:
        return "active", []
    if s in STATUS_VALUES:
        return s, []
    return "active", [f"unknown status '{cell.strip()}' (use {', '.join(STATUS_VALUES)})"]


def parse_sheet_tags(cell: str) -> tuple[list[str], list[str]]:
    """Split a Tags cell into (topic_tags, kinds).

    Separators: comma or semicolon.  Kind words (repo, skill, cli, ...) become
    kinds; everything else is mapped to its canonical tag via tag_aliases.json.
    """
    topics: list[str] = []
    kinds: list[str] = []
    for raw in re.split(r"[,;]", cell or ""):
        t = raw.strip().lower()
        if not t:
            continue
        if t in KIND_LABELS:
            if t not in kinds:
                kinds.append(t)
            continue
        t = canonical_tag(t)
        if t not in topics:
            topics.append(t)
    return topics, sorted(kinds)

# ── URL normalisation ───────────────────────────────────────────────────────

def normalise_url(raw: str) -> str:
    """Lowercase scheme+host, strip fragment, trailing slash."""
    raw = raw.strip()
    if not raw:
        return ""
    parts = urlsplit(raw)
    scheme = (parts.scheme or "https").lower()
    netloc = (parts.netloc or "").lower()
    path = parts.path.rstrip("/") or ""
    return urlunsplit((scheme, netloc, path, parts.query, ""))


# ── Date helpers ────────────────────────────────────────────────────────────

_DATE_RE = re.compile(
    r"(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})"
    r"|(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})"
)

def parse_date(raw: str) -> str:
    """Best-effort parse into YYYY-MM-DD.  Returns '' on failure."""
    raw = raw.strip()
    if not raw:
        return ""
    m = _DATE_RE.search(raw)
    if not m:
        return ""
    if m.group(1):  # YYYY-MM-DD
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    # DD/MM/YYYY
    return f"{m.group(6)}-{int(m.group(5)):02d}-{int(m.group(4)):02d}"


def earlier(a: str, b: str) -> str:
    if not a:
        return b
    if not b:
        return a
    return a if a <= b else b


# ── Category mapping ────────────────────────────────────────────────────────

_CATEGORY_MAP = {
    "tool": "tool",
    "tools": "tool",
    "reference": "reference",
    "tutorial": "tutorial",
    "news": "news",
    "research": "research",
    "community": "community",
    "other": "other",
}

def normalise_category(raw: str) -> str:
    return _CATEGORY_MAP.get(raw.strip().lower(), "other")


# ── Tab-name → tag ──────────────────────────────────────────────────────────

def tab_to_tag(tab_name: str) -> str:
    """Convert a tab title into a lowercase tag slug."""
    return re.sub(r"[\s/]+", "-", tab_name.strip()).lower()


# ── Core sync logic ────────────────────────────────────────────────────────

def fetch_all_tabs(service) -> list[tuple[str, list[list[str]]]]:
    """Return [(tab_name, rows), ...] for every tab in the spreadsheet."""
    meta = service.spreadsheets().get(spreadsheetId=SPREADSHEET_ID).execute()
    sheets = meta.get("sheets", [])
    tab_names = [s["properties"]["title"] for s in sheets]

    result = []
    for name in tab_names:
        resp = (
            service.spreadsheets()
            .values()
            .get(spreadsheetId=SPREADSHEET_ID, range=f"'{name}'")
            .execute()
        )
        rows = resp.get("values", [])
        result.append((name, rows))
    return result


def parse_use_when(raw: str) -> list[str]:
    """Split a Use when cell ("phrase; phrase; ...") into its phrases."""
    seen: list[str] = []
    for part in re.split(r"[;\n]", raw or ""):
        phrase = " ".join(part.split()).strip(" .,")
        if phrase and phrase.lower() not in {x.lower() for x in seen}:
            seen.append(phrase)
    return seen


def rows_to_entries(tab_name: str, rows: list[list[str]]) -> list[dict]:
    """Convert sheet rows (with header) into intermediate entry dicts."""
    if len(rows) < 2:
        return []

    header = [h.strip() for h in rows[0]]
    col = {}
    for expected in EXPECTED_HEADERS + OPTIONAL_HEADERS:
        for i, h in enumerate(header):
            if h.lower() == expected.lower():
                col[expected] = i
                break

    entries = []
    tag = tab_to_tag(tab_name)
    for row in rows[1:]:
        def cell(name: str) -> str:
            idx = col.get(name)
            if idx is None or idx >= len(row):
                return ""
            return row[idx].strip()

        link = cell("Link")
        if not link:
            continue

        norm = normalise_url(link)
        if not norm:
            continue

        date_str = parse_date(cell("Date"))
        cat_raw = cell("Category")
        category = normalise_category(cat_raw) if cat_raw else "other"
        tags = [tag]
        # The tab and Category names map to topic tags through the aliases
        # (e.g. "RAG & Knowledge" -> rag, "Code & Supply Chain" -> security).
        tab_tag = canonical_tag(tab_name)
        if tab_tag != tab_name.strip().lower() and tab_tag not in tags:
            tags.append(tab_tag)
        if cat_raw and cat_raw.lower() not in ("", "other", tag):
            cat_tag = canonical_tag(cat_raw)
            if cat_tag not in tags:
                tags.append(cat_tag)
        sheet_tags, sheet_kinds = parse_sheet_tags(cell("Tags"))
        tags += [t for t in sheet_tags if t not in tags]
        relations, rel_warn = parse_relations(cell("Relations"))
        status, status_warn = parse_status(cell("Status"))
        row_warnings = [f"{tab_name}: {link}: {w}" for w in rel_warn + status_warn]

        entries.append({
            "url": link,
            "_norm": norm,
            "title": cell("Name/Author") or link,
            "summary": cell("Function/Summary"),
            "category": category,
            "tags": tags,
            "placements": [{"branch": tag, "topic": cat_raw or None}],
            "created": date_str,
            "notes": cell("Review/Notes"),
            "sheet_kinds": sheet_kinds,
            "sheet_relations": relations,
            "use_when": parse_use_when(cell("Use when")),
            "status": status,
            "warnings": row_warnings,
        })
    return entries


def merge_entries(all_entries: list[dict]) -> list[dict]:
    """Deduplicate by normalised URL.  Earliest date wins; tags merge."""
    by_url: dict[str, dict] = {}
    for e in all_entries:
        norm = e["_norm"]
        if norm in by_url:
            existing = by_url[norm]
            existing["tags"] = sorted(set(existing["tags"]) | set(e["tags"]))
            existing["sheet_kinds"] = sorted(
                set(existing.get("sheet_kinds", [])) | set(e.get("sheet_kinds", []))
            )
            existing["placements"] = existing.get("placements", []) + [
                p for p in e.get("placements", [])
                if p not in existing.get("placements", [])
            ]
            existing["created"] = earlier(existing["created"], e["created"])
            existing["sheet_relations"] = existing.get("sheet_relations", []) + [
                rel for rel in e.get("sheet_relations", [])
                if rel not in existing.get("sheet_relations", [])
            ]
            existing["use_when"] = existing.get("use_when", []) + [
                u for u in e.get("use_when", [])
                if u.lower() not in {x.lower() for x in existing.get("use_when", [])}
            ]
            # A URL on several tabs takes the most severe status any row gives it.
            existing["status"] = max(
                existing.get("status", "active"), e.get("status", "active"),
                key=lambda st: _STATUS_RANK.get(st, 0))
            existing["warnings"] = existing.get("warnings", []) + e.get("warnings", [])
            if not existing["notes"] and e["notes"]:
                existing["notes"] = e["notes"]
            if not existing["summary"] and e["summary"]:
                existing["summary"] = e["summary"]
        else:
            by_url[norm] = dict(e)
    return list(by_url.values())


def load_resource_ids() -> dict[str, int]:
    """Load the URL -> id map; on first run, seed it from resources.json so
    the ids already published stay as they are."""
    if RESOURCE_IDS_FILE.exists():
        return json.loads(RESOURCE_IDS_FILE.read_text(encoding="utf-8"))
    ids: dict[str, int] = {}
    if RESOURCES_FILE.exists():
        for r in json.loads(RESOURCES_FILE.read_text(encoding="utf-8")):
            norm = normalise_url(r.get("url", ""))
            if norm and r.get("id") is not None:
                ids.setdefault(norm, int(r["id"]))
    return ids


def build_resources(merged: list[dict], first_seen: dict[str, str] | None = None,
                    today: str | None = None,
                    ids: dict[str, int] | None = None,
                    warnings: list[str] | None = None) -> list[dict]:
    """Shape into the final JSON schema.

    `first_seen` maps normalised URL -> YYYY-MM-DD and is updated in place:
    URLs not in it yet are recorded as first seen `today`.

    `ids` maps normalised URL -> id and is updated in place: known URLs keep
    their id, new URLs get the next unused id (never one a removed URL had).

    `warnings`, if given, receives the row problems found while parsing
    (relations, status); the quality report lists them.
    """
    today = today or datetime.date.today().isoformat()
    first_seen = {} if first_seen is None else first_seen
    ids = {} if ids is None else ids
    next_id = max(ids.values(), default=0) + 1
    resources = []
    for e in merged:
        if e["_norm"] not in ids:
            ids[e["_norm"]] = next_id
            next_id += 1
        idx = ids[e["_norm"]]
        seen = first_seen.setdefault(e["_norm"], today)
        resources.append({
            "id": idx,
            "url": e["url"],
            "title": e["title"],
            "summary": e["summary"],
            "category": e["category"],
            "tags": e["tags"],
            "placements": e.get("placements", []),
            "source_file": "",
            "created": e["created"],
            "added_at": e["created"] or seen,
            "date_source": "sheet" if e["created"] else "first_seen",
            "notes": e["notes"],
            # Kinds stated in the sheet; apply_kinds() adds the URL-derived ones.
            "kinds": sorted(e.get("sheet_kinds", [])),
        })
        if e.get("use_when"):
            resources[-1]["use_when"] = e["use_when"]
        if e.get("status", "active") != "active":
            resources[-1]["status"] = e["status"]
    found = resolve_relations(resources, merged, ids)
    if warnings is not None:
        warnings.extend(found)
    return resources


def resolve_relations(resources: list[dict], merged: list[dict],
                      ids: dict[str, int]) -> list[str]:
    """Turn each row's raw Relations targets (URL or id) into resource ids.

    Sets resources[i]["relations"] = [{"type", "id"}] where any resolve, and
    returns warnings for targets that match no resource in the sheet.
    """
    present = {r["id"] for r in resources}
    warnings: list[str] = []
    for r, e in zip(resources, merged):
        out: list[dict] = []
        for rel, target in e.get("sheet_relations", []):
            tid = int(target) if target.isdigit() else ids.get(normalise_url(target))
            if tid is None or tid not in present:
                warnings.append(f"{r['url']}: {rel} target not in the sheet: {target}")
                continue
            if tid == r["id"]:
                continue
            item = {"type": rel, "id": tid}
            if item not in out:
                out.append(item)
        if out:
            r["relations"] = sorted(out, key=lambda x: (x["type"], x["id"]))
        warnings.extend(e.get("warnings", []))
    for w in warnings:
        print(f"::warning::{w}")
    return warnings


# ── Entry point ─────────────────────────────────────────────────────────────

def main() -> None:
    creds_json = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "")
    if not creds_json:
        print("ERROR: GOOGLE_SERVICE_ACCOUNT_JSON not set", file=sys.stderr)
        sys.exit(1)

    creds_info = json.loads(creds_json)
    creds = Credentials.from_service_account_info(creds_info, scopes=SCOPES)
    service = build("sheets", "v4", credentials=creds)

    print(f"Fetching spreadsheet {SPREADSHEET_ID} …")
    tabs = fetch_all_tabs(service)
    print(f"Found {len(tabs)} tabs: {[t[0] for t in tabs]}")

    all_entries: list[dict] = []
    for tab_name, rows in tabs:
        entries = rows_to_entries(tab_name, rows)
        print(f"  {tab_name}: {len(rows)-1 if len(rows) > 1 else 0} data rows → {len(entries)} entries")
        all_entries.extend(entries)

    merged = merge_entries(all_entries)
    print(f"Total after dedup: {len(merged)}")

    first_seen = {}
    if FIRST_SEEN_FILE.exists():
        first_seen = json.loads(FIRST_SEEN_FILE.read_text(encoding="utf-8"))
    ids = load_resource_ids()
    sheet_warnings: list[str] = []
    resources = build_resources(merged, first_seen, ids=ids, warnings=sheet_warnings)

    RESOURCES_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(RESOURCES_FILE, "w", encoding="utf-8") as f:
        json.dump(resources, f, ensure_ascii=False, indent=2)
    print(f"Wrote {len(resources)} entries to {RESOURCES_FILE}")

    with open(FIRST_SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(first_seen.items())), f, ensure_ascii=False, indent=2)

    with open(RESOURCE_IDS_FILE, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(ids.items(), key=lambda kv: kv[1])), f,
                  ensure_ascii=False, indent=2)

    apply_auto_tags(resources)
    apply_kinds(resources)
    tagged = sum(1 for r in resources if r.get("auto_tags"))
    total_tags = sum(len(r.get("auto_tags", [])) for r in resources)
    multi_kind = sum(1 for r in resources if len(r.get("kinds", [])) >= 2)
    print(f"Auto-tags: {tagged}/{len(resources)} resources, {total_tags} concept tags")
    print(f"Kinds: {multi_kind} resources have 2+ kinds")

    with open(RESOURCES_FILE, "w", encoding="utf-8") as f:
        json.dump(resources, f, ensure_ascii=False, indent=2)

    graph = write_graph(resources, branch_labels={tab_to_tag(name): name for name, _ in tabs})
    print(f"Wrote graph.json: {len(graph['nodes'])} nodes, {len(graph['edges'])} edges")

    llms, llms_full = write_llms_txt(resources, graph)
    print(f"Wrote llms.txt ({len(llms)} bytes), llms-full.txt ({len(llms_full)} bytes)")

    write_capture_vocab()
    print("Wrote skills/knowledgebase-capture/references/vocabulary.md")

    report = write_quality_report(resources, sheet_warnings=sheet_warnings)
    print(f"Wrote quality_report.json: {len(report['validation'])} validation problems, "
          f"{len(report['no_summary'])} without a summary, "
          f"{len(report['short_summary_under_50_chars'])} with a short one")


if __name__ == "__main__":
    main()
