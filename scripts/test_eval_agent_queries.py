#!/usr/bin/env python3
"""Evaluation tests for real coding-agent queries.

Driven by scripts/eval_agent_queries.yaml.  Tests the broad multi-topic
query pattern that agents use when surveying, the sub-query decomposition
path, and the diagnostic no-results messages.

Run:  python -m pytest scripts/test_eval_agent_queries.py -v
"""

import importlib.util
import json
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
EVAL_FILE = REPO_ROOT / "scripts" / "eval_agent_queries.yaml"


@pytest.fixture(scope="module")
def kb():
    """Load mcp_server pointed at the real data/resources.json."""
    spec = importlib.util.spec_from_file_location(
        "mcp_server_agent_eval",
        str(Path(__file__).resolve().parent / "mcp_server.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not mod.RESOURCES_FILE.exists():
        pytest.skip("data/resources.json not present")
    return mod


@pytest.fixture(scope="module")
def config():
    return yaml.safe_load(EVAL_FILE.read_text(encoding="utf-8"))


def _top_ids(mod, query, n=10, kind=""):
    resources = json.loads(mod.RESOURCES_FILE.read_text(encoding="utf-8"))
    if kind:
        resources = [r for r in resources if kind in r.get("kinds", [])]
    graph = mod._load_graph()
    results, _, _ = mod._graph_retrieve(query, resources, graph, n, kind)
    return [r.get("id") for _, r, _, _ in results]


def _query_kb_ids(mod, query, n=10, kind=""):
    out = mod.query_kb(query=query, max_results=n, kind=kind)
    ids = []
    for line in out.split("\n"):
        if "**id=" in line:
            try:
                rid = int(line.split("id=")[1].split("*")[0])
                ids.append(rid)
            except (ValueError, IndexError):
                pass
    return ids, out


class TestAgentPositive:
    def test_agent_positive_queries(self, kb, config):
        for case in config.get("agent_positive", []):
            query = case["query"]
            kind = case.get("kind", "")
            expected = case.get("expected_ids", [])
            k = case.get("k", 10)
            min_results = case.get("min_results", 0)
            any_of = case.get("any_of", False)
            comment = case.get("comment", "")

            ids, _ = _query_kb_ids(kb, query, k, kind)

            if expected:
                if any_of:
                    found = [eid for eid in expected if eid in ids]
                    assert found, (
                        f"Query '{query}': none of {expected} in top-{k} "
                        f"{ids}. {comment}"
                    )
                else:
                    missing = [eid for eid in expected if eid not in ids]
                    assert not missing, (
                        f"Query '{query}': {missing} not in top-{k} "
                        f"{ids}. {comment}"
                    )
            if min_results:
                assert len(ids) >= min_results, (
                    f"Query '{query}': expected >= {min_results} results, "
                    f"got {len(ids)}. {comment}"
                )


class TestAgentNoResults:
    def test_no_results_with_diagnostic_message(self, kb, config):
        for case in config.get("agent_no_results", []):
            query = case["query"]
            comment = case.get("comment", "")
            ids, out = _query_kb_ids(kb, query)

            assert len(ids) == 0, (
                f"Query '{query}': expected 0 results but got {len(ids)}: "
                f"{ids}. {comment}"
            )
            if case.get("check_message"):
                assert "Unrecognized terms" in out or "not in any KB" in out, (
                    f"Query '{query}': missing diagnostic in no-results "
                    f"message. {comment}"
                )


class TestDecomposePositive:
    def test_decomposition_finds_results(self, kb, config):
        for case in config.get("decompose_positive", []):
            query = case["query"]
            expected = case.get("expected_ids", [])
            k = case.get("k", 10)
            any_of = case.get("any_of", False)
            comment = case.get("comment", "")

            ids, _ = _query_kb_ids(kb, query, k)

            if expected:
                if any_of:
                    found = [eid for eid in expected if eid in ids]
                    assert found, (
                        f"Query '{query}': none of {expected} in top-{k} "
                        f"{ids}. {comment}"
                    )
                else:
                    missing = [eid for eid in expected if eid not in ids]
                    assert not missing, (
                        f"Query '{query}': {missing} not in top-{k} "
                        f"{ids}. {comment}"
                    )


class TestAgentNegative:
    def test_negative_queries_abstain(self, kb, config):
        for case in config.get("agent_negative", []):
            query = case["query"]
            comment = case.get("comment", "")
            ids, _ = _query_kb_ids(kb, query)

            assert len(ids) == 0, (
                f"Query '{query}': expected 0 results but got {len(ids)}: "
                f"{ids}. {comment}"
            )


class TestHeldOut:
    """Held-out queries: written before tuning, used only for final evaluation."""

    def test_held_out_positive(self, kb, config):
        for case in config.get("held_out", []):
            query = case["query"]
            expected = case.get("expected_ids", [])
            k = case.get("k", 10)
            any_of = case.get("any_of", False)
            comment = case.get("comment", "")

            ids, _ = _query_kb_ids(kb, query, k)

            if expected and any_of:
                found = [eid for eid in expected if eid in ids]
                assert found, (
                    f"[HELD-OUT] Query '{query}': none of {expected} in "
                    f"top-{k} {ids}. {comment}"
                )
            elif expected:
                missing = [eid for eid in expected if eid not in ids]
                assert not missing, (
                    f"[HELD-OUT] Query '{query}': {missing} not in "
                    f"top-{k} {ids}. {comment}"
                )

    def test_held_out_negative(self, kb, config):
        for case in config.get("held_out_negative", []):
            query = case["query"]
            comment = case.get("comment", "")
            ids, _ = _query_kb_ids(kb, query)

            assert len(ids) == 0, (
                f"[HELD-OUT] Query '{query}': expected 0 results but got "
                f"{len(ids)}: {ids}. {comment}"
            )
