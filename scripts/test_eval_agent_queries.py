#!/usr/bin/env python3
"""Evaluation tests for real coding-agent queries.

Driven by scripts/eval_agent_queries.yaml.  Tests the broad multi-topic
query pattern that agents use when surveying, the sub-query decomposition
path, and the diagnostic no-results messages.

Run:  python -m pytest scripts/test_eval_agent_queries.py -v
"""

import importlib.util
import json
import re
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
EVAL_FILE = REPO_ROOT / "scripts" / "eval_agent_queries.yaml"

# Direct result lines start with "- **id=NNN**"; related-resource lines
# inside the entity card are indented ("  - **id=NNN**") or appear after
# "related (" sections.  Only match unindented lines.
_DIRECT_RESULT_RE = re.compile(r"^- \*\*id=(\d+)\*\*", re.MULTILINE)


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


def _direct_result_ids(output: str) -> list[int]:
    """Extract only direct-result resource IDs from query_kb output.

    Direct results are lines starting with '- **id=NNN**' at column 0.
    Related-resource lines inside the top-match entity card are indented
    and must NOT be counted.
    """
    return [int(m.group(1)) for m in _DIRECT_RESULT_RE.finditer(output)]


def _query_kb_ids(mod, query, n=10, kind=""):
    out = mod.query_kb(query=query, max_results=n, kind=kind)
    return _direct_result_ids(out), out


class TestDirectResultParsing:
    """Regression: related-resource IDs must not be counted as direct results."""

    def test_related_ids_excluded(self, kb):
        """query_kb output includes related IDs in the entity card, but
        _direct_result_ids must return only the primary result lines."""
        out = kb.query_kb(query="skill security", max_results=3)
        direct = _direct_result_ids(out)
        # The entity card's related section has indented "  - **id=..." lines.
        all_ids = [
            int(m.group(1))
            for m in re.finditer(r"\*\*id=(\d+)\*\*", out)
        ]
        assert len(direct) <= 3, (
            f"max_results=3 but got {len(direct)} direct results: {direct}"
        )
        assert len(all_ids) > len(direct), (
            "Expected related IDs in the entity card to produce more "
            f"**id= occurrences than direct results: all={len(all_ids)} "
            f"direct={len(direct)}"
        )

    def test_direct_count_matches_max_results(self, kb):
        for n in (2, 5):
            out = kb.query_kb(query="agent memory", max_results=n)
            direct = _direct_result_ids(out)
            assert len(direct) <= n, (
                f"max_results={n} but got {len(direct)} direct results"
            )


class TestCorpusPropagation:
    """Regression: corpus must reach _partial_topic_weights through every path."""

    def _make_kind_scenario(self, kb):
        """Return (skill_resources, all_resources, graph) for deterministic tests."""
        resources = kb._load_resources()
        skills = [r for r in resources if "skill" in r.get("kinds", [])]
        graph = kb._load_graph()
        return skills, resources, graph

    def test_graph_retrieve_uses_corpus(self, kb):
        """_graph_retrieve with corpus= should not flag terms that exist in
        the full corpus as unknown, even if they're absent from the filtered set."""
        skills, all_res, graph = self._make_kind_scenario(kb)
        q = "testing verification debugging code review security"
        without_corpus, _, _ = kb._graph_retrieve(q, skills, graph, 10, "skill")
        with_corpus, _, _ = kb._graph_retrieve(q, skills, graph, 10, "skill",
                                               corpus=all_res)
        assert len(with_corpus) >= len(without_corpus), (
            f"corpus= should not reduce results: without={len(without_corpus)} "
            f"with={len(with_corpus)}"
        )

    def test_bm25_uses_corpus(self, kb):
        """_search_resources with corpus= should not flag terms that exist in
        the full corpus as unknown."""
        skills, all_res, _ = self._make_kind_scenario(kb)
        q = "testing verification debugging code review security"
        without = kb._search_resources(q, skills, 10)
        with_c = kb._search_resources(q, skills, 10, corpus=all_res)
        assert len(with_c) >= len(without), (
            f"corpus= should not reduce BM25 results: without={len(without)} "
            f"with={len(with_c)}"
        )

    def test_run_retrieval_threads_corpus_in_entity_mode(self, kb):
        """_run_retrieval must pass corpus to _graph_retrieve in entity mode."""
        skills, all_res, graph = self._make_kind_scenario(kb)
        q = "testing verification debugging code review security"
        kb._skip_embeddings = True
        try:
            results, _, mode, _ = kb._run_retrieval(q, skills, all_res, graph, 10, "skill")
        finally:
            kb._skip_embeddings = False
        assert mode == "entity"
        assert len(results) > 0, "Entity mode with corpus should return results for Q1"

    def test_fused_retrieve_threads_corpus(self, kb):
        """_fused_retrieve with corpus= must pass it to _graph_retrieve and BM25."""
        skills, all_res, graph = self._make_kind_scenario(kb)
        q = "testing verification debugging code review security"
        without = kb._fused_retrieve(q, skills, graph, 10, "skill",
                                     paths=("graph", "bm25"), strategy="rrf")
        with_c = kb._fused_retrieve(q, skills, graph, 10, "skill",
                                    paths=("graph", "bm25"), strategy="rrf",
                                    corpus=all_res)
        assert len(with_c) >= len(without), (
            f"corpus= should not reduce fused results: without={len(without)} "
            f"with={len(with_c)}"
        )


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
                assert "Unrecognized terms" in out or "unknown" in out.lower(), (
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

    def test_decompose_preserves_ranking(self, kb):
        """Decomposed results must keep their significant-term ranking,
        not be re-sorted by raw score from different sub-queries."""
        resources = kb._load_resources()
        graph = kb._load_graph()
        merged, used = kb._decompose_query(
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
                        f"Decomposed results not ranked by sig-term hits: "
                        f"id={r['id']} has {hits} but follows {prev_hits}"
                    )
                prev_hits = hits


class TestAgentNegative:
    def test_negative_queries_abstain(self, kb, config):
        for case in config.get("agent_negative", []):
            query = case["query"]
            comment = case.get("comment", "")
            ids, _ = _query_kb_ids(kb, query)

            assert len(ids) == 0, (
                f"Query '{query}': expected 0 direct results "
                f"but got {len(ids)}: {ids}. {comment}"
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


# ── Cascade mode (requires embedding model) ─────────────────────────────────

@pytest.mark.embeddings
class TestAgentCascade:
    """Agent queries in cascade mode (graph + BM25 + dense)."""

    def test_cascade_positive(self, kb, config):
        if kb._search_mode() != "cascade":
            pytest.skip("Cascade search not available")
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
                        f"[CASCADE] Query '{query}': none of {expected} in "
                        f"top-{k} {ids}. {comment}"
                    )
            if min_results:
                assert len(ids) >= min_results, (
                    f"[CASCADE] Query '{query}': expected >= {min_results} "
                    f"results, got {len(ids)}. {comment}"
                )

    def test_cascade_decompose(self, kb, config):
        if kb._search_mode() != "cascade":
            pytest.skip("Cascade search not available")
        for case in config.get("decompose_positive", []):
            query = case["query"]
            expected = case.get("expected_ids", [])
            k = case.get("k", 10)
            any_of = case.get("any_of", False)
            comment = case.get("comment", "")

            ids, _ = _query_kb_ids(kb, query, k)

            if expected and any_of:
                found = [eid for eid in expected if eid in ids]
                assert found, (
                    f"[CASCADE] Query '{query}': none of {expected} in "
                    f"top-{k} {ids}. {comment}"
                )

    def test_cascade_negative(self, kb, config):
        if kb._search_mode() != "cascade":
            pytest.skip("Cascade search not available")
        for case in config.get("agent_negative", []):
            query = case["query"]
            comment = case.get("comment", "")
            ids, _ = _query_kb_ids(kb, query)
            assert len(ids) == 0, (
                f"[CASCADE] Query '{query}': expected 0 but got "
                f"{len(ids)}: {ids}. {comment}"
            )
