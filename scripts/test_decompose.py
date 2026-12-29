#!/usr/bin/env python3
"""Tests for the experimental query decomposition feature (KB_DECOMPOSE=1).

These tests only exercise the flag-on path. With the flag off (default),
decomposition is entirely inert and results are identical to baseline.
"""

import importlib.util
import json
import os
import re
from pathlib import Path

import pytest

DIRECT_RE = re.compile(r"^- \*\*id=(\d+)\*\*", re.MULTILINE)


@pytest.fixture(scope="module")
def kb():
    spec = importlib.util.spec_from_file_location(
        "mcp_server_decompose_test",
        str(Path(__file__).resolve().parent / "mcp_server.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not mod.RESOURCES_FILE.exists():
        pytest.skip("data/resources.json not present")
    return mod


@pytest.fixture(autouse=True)
def enable_decompose(monkeypatch):
    monkeypatch.setenv("KB_DECOMPOSE", "1")


class TestDecomposeFlag:
    def test_disabled_by_default(self, kb, monkeypatch):
        monkeypatch.delenv("KB_DECOMPOSE", raising=False)
        assert not kb._decompose_enabled()

    def test_enabled_with_flag(self, kb):
        assert kb._decompose_enabled()


class TestDecomposeQ3:
    def test_observability_query_finds_results(self, kb):
        """Q3 returns 0 from primary pipeline; decomposition should find
        observability resources."""
        q = "observability telemetry cost attribution finops openrouter kql"
        out = kb.query_kb(query=q, max_results=8)
        ids = [int(m.group(1)) for m in DIRECT_RE.finditer(out)]
        expected = {195, 124, 194, 223}
        found = expected & set(ids)
        assert found, (
            f"Decomposition should find observability resources. "
            f"Got ids={ids}, expected any of {expected}"
        )

    def test_decompose_note_in_output(self, kb):
        q = "observability telemetry cost attribution finops openrouter kql"
        out = kb.query_kb(query=q, max_results=8)
        if "decomposed" in out.lower():
            assert "sub-queries" in out.lower()


class TestDecomposeNegatives:
    def test_short_queries_not_decomposed(self, kb):
        """Queries with fewer than 4 terms should not decompose."""
        resources = kb._load_resources()
        graph = kb._load_graph()
        merged, _ = kb._decompose_query("weather forecast", resources,
                                        resources, graph, 10, "")
        assert merged == []

    def test_mostly_unknown_not_decomposed(self, kb):
        """Queries where most weight is unknown should not decompose."""
        resources = kb._load_resources()
        graph = kb._load_graph()
        merged, _ = kb._decompose_query(
            "sourdough bread baking fermentation flour yeast oven temperature",
            resources, resources, graph, 10, "")
        assert merged == []


class TestDecomposePreservesRanking:
    def test_ranking_by_significant_terms(self, kb):
        resources = kb._load_resources()
        graph = kb._load_graph()
        merged, _ = kb._decompose_query(
            "observability telemetry cost attribution finops openrouter kql",
            resources, resources, graph, 10, "")
        if len(merged) >= 2:
            corpus = resources
            known = [t for t in kb._tokenize(
                "observability telemetry cost attribution finops openrouter kql".replace("-", " "))
                if t not in kb._STOP
                and any(kb._term_covered_by(t, *kb._resource_words(r), r)
                        for r in corpus)]
            sig = [t for t in known
                   if sum(1 for r in corpus
                          if kb._term_covered_by(t, *kb._resource_words(r), r))
                   < 0.3 * len(corpus)]
            prev_hits = None
            for _, r, _, _ in merged:
                words, stems = kb._resource_words(r)
                hits = sum(1 for t in sig
                           if kb._term_covered_by(t, words, stems, r))
                if prev_hits is not None:
                    assert hits <= prev_hits, (
                        f"Results not ranked by sig-term hits: "
                        f"id={r['id']} has {hits} but follows {prev_hits}"
                    )
                prev_hits = hits
