#!/usr/bin/env python3
"""Deterministic checks on the synced data; exits 1 if any row fails one.

    python scripts/validate_kb.py [--summary FILE]

Reads data/resources.json, data/tabs.json and the sheet warnings the sync
stored in data/quality_report.json.  The rules (closed tab and Category
list, at most 2 tabs per link, Function/Summary, Use when and a kind on every
row, valid Relations and Status) are the capture skill's; nothing here calls a
model or the network.  The sync workflow runs this after every sync: a failing
check turns the run red but does not hold the data back.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from build_auto_tags import validate_resources  # noqa: E402
from build_graph import TABS_FILE, load_tab_definitions  # noqa: E402

DATA = HERE.parent / "data"


def to_markdown(problems: list[dict]) -> str:
    if not problems:
        return "## Data validation\n\nAll rows pass.\n"
    out = ["## Data validation", "",
           f"**{len(problems)} problems.** Fix them in the Sheet; the next sync re-checks.", "",
           "| id | check | problem | link |", "|---|---|---|---|"]
    for p in problems:
        msg = p["message"].replace("|", "\\|")
        out.append(f"| {p['id'] if p['id'] is not None else '-'} | {p['check']} | {msg} | {p['url']} |")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", default=str(DATA), help="data directory")
    ap.add_argument("--summary", default=None, help="append a Markdown table to this file")
    args = ap.parse_args(argv)
    data = Path(args.data)
    tabs_file = data / "tabs.json" if (data / "tabs.json").exists() else TABS_FILE
    if not tabs_file.exists():
        print(f"ERROR: no closed tab list at {tabs_file}", file=sys.stderr)
        return 2
    resources = json.loads((data / "resources.json").read_text(encoding="utf-8"))
    report_file = data / "quality_report.json"
    report = json.loads(report_file.read_text(encoding="utf-8")) if report_file.exists() else {}
    sheet_warnings = [p["message"] for p in report.get("validation", []) if p.get("check") == "sheet"]
    problems = validate_resources(resources, load_tab_definitions(tabs_file), sheet_warnings)
    md = to_markdown(problems)
    print(md)
    if args.summary:
        with open(args.summary, "a", encoding="utf-8") as f:
            f.write(md)
    for p in problems:
        print(f"::warning::validation: {p['id']}: {p['check']}: {p['message']}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
