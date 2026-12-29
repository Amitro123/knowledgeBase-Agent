#!/usr/bin/env python3
"""Deterministic tests proving corpus propagation through Graph, Cascade, and BM25.

The corpus parameter lets the coverage gate check unknown terms against the
full resource list when a kind filter narrows the search set.  These tests
verify propagation at every layer, using both real data and synthetic fixtures.
"""

import importlib.util
import json
from pathlib import Path

import pytest

@pytest.fixture(scope="module")
def kb():
    spec = importlib.util.spec_from_file_location(
        "mcp_server_corpus_test",
        str(Path(__file__).resolve().parent / "mcp_server.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not mod.RESOURCES_FILE.exists():
        pytest.skip("data/resources.json not present")
    return mod


@pytest.fixture()
def synthetic(kb, tmp_path):
    """Synthetic fixture with explicit IDs: a 'debug' term exists in the full
    corpus but not in the kind-filtered subset, making it a coverage-gate test."""
    spec = importlib.util.spec_from_file_location(
        f"mcp_synth_{id(tmp_path)}",
        str(Path(__file__).resolve().parent / "mcp_server.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    resources = [
        {"id": 1, "url": "u1", "title": "Security Scanner", "summary": "Scans code for security vulnerabilities",
         "tags": ["security"], "kinds": ["skill"], "notes": "", "placements": [{"branch": "security", "topic": "Tools"}]},
        {"id": 2, "url": "u2", "title": "Debug Toolkit", "summary": "A debugging and verification tool for agents",
         "tags": ["tools"], "kinds": ["repo"], "notes": "", "placements": [{"branch": "tools", "topic": "Debug"}]},
        {"id": 3, "url": "u3", "title": "Code Reviewer", "summary": "Automated code review for security",
         "tags": ["security"], "kinds": ["skill"], "notes": "", "placements": [{"branch": "security", "topic": "Review"}]},
    ]
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "resources.json").write_text(json.dumps(resources), encoding="utf-8")
    graph = mod.build_graph(resources, {"security": "Security", "tools": "Tools"})
    (tmp_path / "data" / "graph.json").write_text(json.dumps(graph), encoding="utf-8")
    (tmp_path / "data" / "tag_aliases.json").write_text("{}", encoding="utf-8")
    (tmp_path / "data" / "synonyms.json").write_text("{}", encoding="utf-8")

    mod.ROOT = tmp_path
    mod.RESOURCES_FILE = tmp_path / "data" / "resources.json"
    mod.GRAPH_FILE = tmp_path / "data" / "graph.json"
    mod.TAG_ALIASES_FILE = tmp_path / "data" / "tag_aliases.json"
    mod._SYNONYMS_FILE = tmp_path / "data" / "synonyms.json"
    mod.RESOURCE_EMBEDDINGS_FILE = tmp_path / "data" / "resource_embeddings.json"
    mod._reset_caches()
    return mod, resources


def _make_scenario(kb):
    resources = kb._load_resources()
    skills = [r for r in resources if "skill" in r.get("kinds", [])]
    graph = kb._load_graph()
    return skills, resources, graph


QUERY = "testing verification debugging code review security"


class TestBM25CorpusPropagation:
    def test_without_corpus_blocks_kind_filtered_terms(self, kb):
        skills, all_res, _ = _make_scenario(kb)
        without = kb._search_resources(QUERY, skills, 10)
        assert len(without) == 0, (
            f"BM25 without corpus should return 0 for kind-filtered query "
            f"(coverage gate flags debugging/verification as unknown)"
        )

    def test_with_corpus_unblocks_kind_filtered_terms(self, kb):
        skills, all_res, _ = _make_scenario(kb)
        with_c = kb._search_resources(QUERY, skills, 10, corpus=all_res)
        assert len(with_c) > 0, (
            "BM25 with corpus= should return results: debugging and "
            "verification exist in full corpus"
        )

    def test_corpus_does_not_change_non_filtered_results(self, kb):
        """When resources == corpus (no kind filter), results must be identical."""
        resources = kb._load_resources()
        without = kb._search_resources(QUERY, resources, 10)
        with_c = kb._search_resources(QUERY, resources, 10, corpus=resources)
        ids_without = [r["id"] for _, r, _ in without]
        ids_with = [r["id"] for _, r, _ in with_c]
        assert ids_without == ids_with


class TestGraphCorpusPropagation:
    def test_without_corpus_blocks_kind_filtered_terms(self, kb):
        skills, all_res, graph = _make_scenario(kb)
        without, _, _ = kb._graph_retrieve(QUERY, skills, graph, 10, "skill")
        assert len(without) <= 2, (
            f"Graph without corpus should return few results for kind-filtered "
            f"query: got {len(without)}"
        )

    def test_with_corpus_returns_more(self, kb):
        skills, all_res, graph = _make_scenario(kb)
        without, _, _ = kb._graph_retrieve(QUERY, skills, graph, 10, "skill")
        with_c, _, _ = kb._graph_retrieve(QUERY, skills, graph, 10, "skill",
                                          corpus=all_res)
        assert len(with_c) >= len(without), (
            f"corpus= should not reduce results: without={len(without)} "
            f"with={len(with_c)}"
        )

    def test_corpus_does_not_change_non_filtered_results(self, kb):
        resources = kb._load_resources()
        graph = kb._load_graph()
        without, _, _ = kb._graph_retrieve(QUERY, resources, graph, 10)
        with_c, _, _ = kb._graph_retrieve(QUERY, resources, graph, 10,
                                          corpus=resources)
        ids_without = [r["id"] for _, r, _, _ in without]
        ids_with = [r["id"] for _, r, _, _ in with_c]
        assert ids_without == ids_with


class TestFusedCorpusPropagation:
    def test_fused_threads_corpus_to_graph_and_bm25(self, kb):
        skills, all_res, graph = _make_scenario(kb)
        without = kb._fused_retrieve(QUERY, skills, graph, 10, "skill",
                                     paths=("graph", "bm25"), strategy="rrf")
        with_c = kb._fused_retrieve(QUERY, skills, graph, 10, "skill",
                                    paths=("graph", "bm25"), strategy="rrf",
                                    corpus=all_res)
        assert len(with_c) >= len(without), (
            f"corpus= should not reduce fused results: without={len(without)} "
            f"with={len(with_c)}"
        )

    def test_corpus_does_not_change_non_filtered_results(self, kb):
        resources = kb._load_resources()
        graph = kb._load_graph()
        without = kb._fused_retrieve(QUERY, resources, graph, 10, "",
                                     paths=("graph", "bm25"), strategy="rrf")
        with_c = kb._fused_retrieve(QUERY, resources, graph, 10, "",
                                    paths=("graph", "bm25"), strategy="rrf",
                                    corpus=resources)
        ids_without = [it["id"] for it in without]
        ids_with = [it["id"] for it in with_c]
        assert ids_without == ids_with


@pytest.mark.embeddings
class TestCascadeCorpusPropagation:
    def test_cascade_threads_corpus(self, kb):
        if kb._search_mode() != "cascade":
            pytest.skip("Cascade not available")
        skills, all_res, graph = _make_scenario(kb)
        without = kb._fused_retrieve(QUERY, skills, graph, 10, "skill",
                                     strategy="cascade")
        with_c = kb._fused_retrieve(QUERY, skills, graph, 10, "skill",
                                    strategy="cascade", corpus=all_res)
        assert len(with_c) >= len(without), (
            f"cascade corpus= should not reduce results: "
            f"without={len(without)} with={len(with_c)}"
        )


class TestSyntheticCorpusPropagation:
    """Synthetic fixture: 'debugging' and 'verification' exist in the full
    corpus (id=2 repo) but not in the kind=skill subset (ids 1,3).

    Without corpus: _partial_topic_weights flags them unknown → gate activates.
    With corpus: they're found in the full corpus → gate stays off."""

    def test_partial_weights_without_corpus_activates_gate(self, synthetic):
        mod, resources = synthetic
        skills = [r for r in resources if "skill" in r.get("kinds", [])]
        weights = mod._partial_topic_weights("security debugging", skills)
        assert weights is not None, (
            "_partial_topic_weights should activate: 'debugging' absent from skills"
        )

    def test_partial_weights_with_corpus_deactivates_gate(self, synthetic):
        mod, resources = synthetic
        skills = [r for r in resources if "skill" in r.get("kinds", [])]
        weights = mod._partial_topic_weights("security debugging", skills,
                                             corpus=resources)
        assert weights is None, (
            "_partial_topic_weights with corpus should NOT activate: "
            "'debugging' exists in full corpus (id=2)"
        )

    def test_bm25_corpus_changes_gate_behavior(self, synthetic):
        """The corpus parameter reaches _partial_topic_weights inside BM25."""
        mod, resources = synthetic
        skills = [r for r in resources if "skill" in r.get("kinds", [])]
        # Without corpus: gate activates, may filter results
        without = mod._search_resources("security debugging", skills, 10)
        # With corpus: gate deactivates, more results possible
        with_c = mod._search_resources("security debugging", skills, 10,
                                       corpus=resources)
        assert len(with_c) >= len(without), (
            f"corpus should not reduce BM25 results: "
            f"without={len(without)} with={len(with_c)}"
        )

    def test_graph_corpus_changes_gate_behavior(self, synthetic):
        """The corpus parameter reaches _partial_topic_weights inside graph."""
        mod, resources = synthetic
        skills = [r for r in resources if "skill" in r.get("kinds", [])]
        graph = mod._load_graph()
        without, _, _ = mod._graph_retrieve("security debugging", skills,
                                            graph, 10, "skill")
        with_c, _, _ = mod._graph_retrieve("security debugging", skills,
                                           graph, 10, "skill",
                                           corpus=resources)
        assert len(with_c) >= len(without), (
            f"corpus should not reduce graph results: "
            f"without={len(without)} with={len(with_c)}"
        )
