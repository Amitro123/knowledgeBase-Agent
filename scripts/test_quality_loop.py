#!/usr/bin/env python3
"""The quality loop: row validation on sync, the local query log, the weekly review."""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import kb_cli  # noqa: E402
import validate_kb  # noqa: E402
from build_auto_tags import build_quality_report, validate_resources  # noqa: E402

TABS = {"agents": {"name": "Agents", "about": "",
                   "categories": {"frameworks": "", "memory & context": ""}},
        "security": {"name": "Security", "about": "", "categories": {"standards & guides": ""}}}


def _row(**over):
    r = {"id": 1, "url": "https://example.com/a", "summary": "A framework for agents.",
         "use_when": ["build an agent"], "kinds": ["repo"],
         "placements": [{"branch": "agents", "topic": "Frameworks"}]}
    r.update(over)
    return r


def _checks(problems):
    return sorted(p["check"] for p in problems)


class TestValidate:
    def test_a_good_row_passes(self):
        assert validate_resources([_row()], TABS) == []

    def test_each_rule(self):
        assert _checks(validate_resources([_row(placements=[{"branch": "learning", "topic": "x"}])], TABS)) == ["tab"]
        assert _checks(validate_resources([_row(placements=[{"branch": "agents", "topic": "Tools"}])], TABS)) == ["category"]
        assert _checks(validate_resources([_row(summary=" ")], TABS)) == ["summary"]
        assert _checks(validate_resources([_row(use_when=[])], TABS)) == ["use_when"]
        assert _checks(validate_resources([_row(kinds=[])], TABS)) == ["kind"]

    def test_category_match_ignores_case(self):
        assert validate_resources([_row(placements=[{"branch": "agents", "topic": "memory & CONTEXT"}])], TABS) == []

    def test_two_tabs_pass_three_fail(self):
        two = [{"branch": "agents", "topic": "Frameworks"},
               {"branch": "security", "topic": "Standards & Guides"}]
        assert validate_resources([_row(placements=two)], TABS) == []
        three = two + [{"branch": "agents", "topic": "Memory & Context"}]
        assert validate_resources([_row(placements=three)], TABS) == []  # same tab twice
        extra = {"security": TABS["security"], "agents": TABS["agents"],
                 "mcp": {"name": "MCP", "about": "", "categories": {"servers": ""}}}
        three = two + [{"branch": "mcp", "topic": "Servers"}]
        assert _checks(validate_resources([_row(placements=three)], extra)) == ["tabs"]

    def test_sheet_warnings_are_problems(self):
        p = validate_resources([_row()], TABS, ["Agents: https://x: unknown status 'old'"])
        assert p == [{"id": None, "url": "", "check": "sheet",
                      "message": "Agents: https://x: unknown status 'old'"}]

    def test_quality_report_carries_validation(self):
        report = build_quality_report([_row(use_when=[])], ["w"])
        assert [p["check"] for p in report["validation"]] == ["use_when", "sheet"]

    def test_cli_exit_code_and_summary(self, tmp_path):
        (tmp_path / "tabs.json").write_text(json.dumps({"tabs": [
            {"name": "Agents", "about": "a", "categories": [{"name": "Frameworks", "about": "f"}]}]}))
        (tmp_path / "resources.json").write_text(json.dumps([_row()]))
        summary = tmp_path / "summary.md"
        assert validate_kb.main(["--data", str(tmp_path), "--summary", str(summary)]) == 0
        assert "All rows pass" in summary.read_text()
        (tmp_path / "resources.json").write_text(json.dumps([_row(use_when=[])]))
        (tmp_path / "quality_report.json").write_text(json.dumps({"validation": [
            {"id": None, "url": "", "check": "sheet", "message": "bad relation"}]}))
        assert validate_kb.main(["--data", str(tmp_path), "--summary", str(summary)]) == 1
        text = summary.read_text()
        assert "2 problems" in text and "use_when" in text and "bad relation" in text


def test_sync_hands_row_warnings_to_the_report():
    from sync_sheets import build_resources, merge_entries, rows_to_entries
    rows = [["Date", "Link", "Name/Author", "Function/Summary", "Category", "Review/Notes",
             "Tags", "Relations", "Status", "Use when"],
            ["", "https://example.com/a", "A", "s", "Frameworks", "", "repo",
             "built_on: https://example.com/missing", "old", "do x"]]
    warnings: list[str] = []
    build_resources(merge_entries(rows_to_entries("Agents", rows)), {}, ids={}, warnings=warnings)
    assert any("unknown status" in w for w in warnings)
    assert any("not in the sheet" in w for w in warnings)


class TestQueryLog:
    @pytest.fixture()
    def kb(self, monkeypatch):
        import mcp_server
        monkeypatch.setenv("KB_RETRIEVAL", "graph")
        return mcp_server

    def test_file_mode_appends_jsonl(self, kb, monkeypatch, tmp_path, capsys):
        log = tmp_path / "sub" / "q.jsonl"
        monkeypatch.setenv("KB_QUERY_LOG", "file")
        monkeypatch.setenv("KB_QUERY_LOG_FILE", str(log))
        kb.query_kb(query="RAG retrieval")
        kb.query_kb(query="zzqx nonexistent thing")
        lines = [json.loads(l) for l in log.read_text().splitlines()]
        assert [l["event"] for l in lines] == ["query_kb", "query_kb"]
        assert lines[0]["outcome"] == "ok" and lines[0]["ids"] and lines[0]["ts"].endswith("Z")
        assert lines[1]["outcome"] == "no_match"
        assert capsys.readouterr().err == ""  # nothing on stderr in file mode

    def test_unwritable_log_never_fails_a_search(self, kb, monkeypatch, tmp_path):
        blocker = tmp_path / "file"
        blocker.write_text("")
        monkeypatch.setenv("KB_QUERY_LOG", "file")
        monkeypatch.setenv("KB_QUERY_LOG_FILE", str(blocker / "q.jsonl"))
        assert "Top match" in kb.query_kb(query="RAG retrieval")

    def test_default_path_is_outside_the_repo(self, kb, monkeypatch):
        monkeypatch.delenv("KB_QUERY_LOG_FILE", raising=False)
        assert kb.query_log_path().name == "query_log.jsonl"
        assert HERE.parent not in kb.query_log_path().parents


class TestReview:
    NOW = datetime(2026, 12, 21, tzinfo=timezone.utc)

    def _line(self, ts, outcome="ok", conf="high", query="q", ids=(1,)):
        return json.dumps({"ts": ts, "event": "query_kb", "query": query, "outcome": outcome,
                           "top_confidence": conf if outcome == "ok" else None, "ids": list(ids)})

    def test_groups_weak_queries_in_the_window(self):
        lines = [
            self._line("2026-12-20T10:00:00Z", "no_match", query="graph rag eval"),
            self._line("2026-12-20T11:00:00Z", "no_match", query="Graph RAG eval"),
            self._line("2026-12-19T11:00:00Z", conf="low", query="vector db", ids=(4, 5)),
            self._line("2026-12-19T12:00:00Z", conf="high", query="mcp"),
            self._line("2026-12-01T12:00:00Z", "no_match", query="too old"),
            "not json",
            json.dumps({"event": "data_refresh"}),
        ]
        review = kb_cli.review_query_log(lines, days=7, now=self.NOW)
        assert review["searches"] == 4
        assert [(w["query"], w["why"], w["count"]) for w in review["weak"]] == [
            ("graph rag eval", "no_match", 2), ("vector db", "low_confidence", 1)]
        assert review["weak"][1]["top_ids"] == [4, 5]
        assert kb_cli.review_query_log(lines, days=None, now=self.NOW)["searches"] == 5

    def test_cli(self, tmp_path, capsys):
        log = tmp_path / "q.jsonl"
        log.write_text(self._line(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                  "no_match", query="a|b") + "\n")
        assert kb_cli.main(["review-log", "--file", str(log)]) == 0
        out = capsys.readouterr().out
        assert "1 searches" in out and "a\\|b" in out and "paraphrase_heldout" in out
        assert kb_cli.main(["review-log", "--file", str(tmp_path / "none.jsonl")]) == 1


def test_weekly_reminder_workflow():
    import yaml
    wf = yaml.safe_load((HERE.parent / ".github/workflows/weekly-review.yml").read_text())
    assert wf["permissions"] == {"issues": "write"}
    on = wf.get("on", wf.get(True))
    assert "schedule" in on and "workflow_dispatch" in on
    run = wf["jobs"]["remind"]["steps"][0]["run"]
    assert "kb-mcp review-log" in run and "still open" in run


def test_sync_workflow_validates_without_blocking_publish():
    import yaml
    wf = yaml.safe_load((HERE.parent / ".github/workflows/sync-sheets.yml").read_text())
    jobs = wf["jobs"]
    assert "validate_kb.py" in jobs["validate"]["steps"][-1]["run"]
    assert "validate" not in jobs["publish"]["needs"]
