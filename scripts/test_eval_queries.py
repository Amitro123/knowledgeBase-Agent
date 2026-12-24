#!/usr/bin/env python3
"""Relevance evaluation tests driven by scripts/eval_queries.yaml.

Each positive query asserts that the expected resource ids appear in the
top-k results from _search_resources.  Negative queries must return 0
results.  Run with:

    python -m pytest scripts/test_eval_queries.py -v

To add a case, edit scripts/eval_queries.yaml — see the comments in that file.
"""

import importlib.util
import json
import os
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
EVAL_FILE = REPO_ROOT / "scripts" / "eval_queries.yaml"


@pytest.fixture(scope="module")
def kb():
    """Load mcp_server pointed at the real data/resources.json."""
    spec = importlib.util.spec_from_file_location(
        "mcp_server_eval",
        str(Path(__file__).resolve().parent / "mcp_server.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not mod.RESOURCES_FILE.exists():
        pytest.skip("data/resources.json not present")
    return mod


@pytest.fixture(scope="module")
def eval_config(kb):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from benchmark_retrieval import expand_tag_cases
    config = yaml.safe_load(EVAL_FILE.read_text(encoding="utf-8"))
    return expand_tag_cases(config, kb._load_resources())


def _top_ids(mod, query, n=10):
    resources = json.loads(mod.RESOURCES_FILE.read_text(encoding="utf-8"))
    results = mod._search_resources(query, resources, n)
    return [r.get("id") for _, r, _ in results]


def _top_ids_entity(mod, query, n=10):
    """Return top-k ids using entity-first graph retrieval."""
    resources = json.loads(mod.RESOURCES_FILE.read_text(encoding="utf-8"))
    graph = mod._load_graph()
    results, _, _ = mod._graph_retrieve(query, resources, graph, n)
    return [r.get("id") for _, r, _, _ in results]


def _top_ids_kind(mod, query, kind, n=10):
    resources = json.loads(mod.RESOURCES_FILE.read_text(encoding="utf-8"))
    resources = [r for r in resources if kind in r.get("kinds", [])]
    results = mod._search_resources(query, resources, n)
    return [r.get("id") for _, r, _ in results]


class TestPositiveQueries:
    def test_positive_queries(self, kb, eval_config):
        results_table = []
        for case in eval_config.get("positive", []):
            query = case["query"]
            expected = case.get("expected_ids", [])
            k = case.get("k", 10)
            min_results = case.get("min_results", 0)
            any_of = case.get("any_of", False)
            comment = case.get("comment", "")

            ids = _top_ids(kb, query, k)

            if expected:
                if any_of:
                    overlap = [eid for eid in expected if eid in ids]
                    assert overlap, (
                        f"Query '{query}': none of expected ids {expected} "
                        f"in top-{k} {ids}. {comment}"
                    )
                else:
                    missing = [eid for eid in expected if eid not in ids]
                    assert not missing, (
                        f"Query '{query}': expected ids {missing} not in top-{k} {ids}. "
                        f"{comment}"
                    )
            if min_results:
                assert len(ids) >= min_results, (
                    f"Query '{query}': expected >= {min_results} results, got {len(ids)}. "
                    f"{comment}"
                )

            results_table.append((query, ids[:5], "PASS"))

        # Print summary table
        print("\n\nEval results:")
        print(f"{'Query':<40} {'Top-5 IDs':<30} {'Status'}")
        print("-" * 80)
        for query, ids, status in results_table:
            print(f"{query:<40} {str(ids):<30} {status}")


class TestNegativeQueries:
    def test_negative_queries(self, kb, eval_config):
        for case in eval_config.get("negative", []):
            query = case["query"]
            comment = case.get("comment", "")
            ids = _top_ids(kb, query, 10)
            assert len(ids) == 0, (
                f"Query '{query}': expected 0 results but got {len(ids)}: {ids}. "
                f"{comment}"
            )


class TestPartialTopicAbstains:
    """A query term no resource contains means the KB doesn't cover the topic.

    Data-independent version of the "weather forecast" negative case: a
    resource mentioning "forecasting" (Reevo's sales forecasting) must not
    answer it in either retrieval path.
    """

    def _with_forecasting(self, kb):
        resources = json.loads(kb.RESOURCES_FILE.read_text(encoding="utf-8"))
        r = dict(resources[0])
        r["summary"] = (r.get("summary") or "") + " Includes revenue forecasting."
        return [r] + resources[1:], r["id"]

    def test_bm25_drops_result_missing_unknown_term(self, kb):
        resources, _ = self._with_forecasting(kb)
        assert kb._search_resources("weather forecast", resources, 10) == []
        assert kb._search_resources("forecasting", resources, 10)

    def test_graph_drops_result_missing_unknown_term(self, kb):
        resources, rid = self._with_forecasting(kb)
        kb._skip_embeddings = True
        try:
            results, _, _ = kb._graph_retrieve(
                "weather forecast", resources, kb._load_graph(), 10)
        finally:
            kb._skip_embeddings = False
        assert rid not in [r["id"] for _, r, _, _ in results]


class TestKindFilter:
    """Verify kind-filtered queries return only resources of that kind."""

    def test_skill_kind_filter(self, kb):
        ids = _top_ids_kind(kb, "security", "skill", 5)
        assert 150 in ids, f"SkillSpector (150) not in skill-filtered top 5: {ids}"

    def test_repo_kind_filter(self, kb):
        ids = _top_ids_kind(kb, "RAG", "repo", 5)
        assert len(ids) > 0, "No repos found for RAG query"
        resources = json.loads(kb.RESOURCES_FILE.read_text(encoding="utf-8"))
        for rid in ids:
            r = next(x for x in resources if x["id"] == rid)
            assert "repo" in r.get("kinds", []), f"id={rid} not a repo but in repo-filtered results"

    def test_kind_query_kb_function(self, kb):
        result = kb.query_kb("security", kind="skill")
        assert "id=" in result
        assert "kind" in result.lower() or "skill" in result.lower()

    def test_kind_query_kb_no_match(self, kb):
        result = kb.query_kb("xyzzy frobnicator", kind="paper")
        assert "No resources" in result


class TestMultiKindItems:
    """Verify resources can have multiple kinds and they're all searchable."""

    def test_multi_kind_exists(self, kb):
        resources = json.loads(kb.RESOURCES_FILE.read_text(encoding="utf-8"))
        multi = [r for r in resources if len(r.get("kinds", [])) >= 2]
        assert len(multi) > 10, f"Expected >10 multi-kind items, got {len(multi)}"

    def test_repo_and_skill(self, kb):
        resources = json.loads(kb.RESOURCES_FILE.read_text(encoding="utf-8"))
        both = [r for r in resources if "repo" in r.get("kinds", []) and "skill" in r.get("kinds", [])]
        assert len(both) > 0, "No resources are both repo and skill"

    def test_get_tag_returns_kinds(self, kb):
        result = kb.get_tag("repo")
        assert "Resources" in result
        assert "id=" in result

    def test_every_resource_has_kind(self, kb):
        resources = json.loads(kb.RESOURCES_FILE.read_text(encoding="utf-8"))
        no_kind = [r["id"] for r in resources if not r.get("kinds")]
        assert not no_kind, f"Resources with no kind: {no_kind}"


class TestKindChecks:
    """YAML-driven kind assignment checks."""

    def test_kind_assignments(self, kb, eval_config):
        resources = json.loads(kb.RESOURCES_FILE.read_text(encoding="utf-8"))
        by_id = {r["id"]: r for r in resources}

        for case in eval_config.get("kind_checks", []):
            rid = case["id"]
            r = by_id.get(rid)
            assert r is not None, f"Resource {rid} not found"
            kinds = r.get("kinds", [])
            comment = case.get("comment", "")

            for expected in case.get("expected_kinds", []):
                assert expected in kinds, (
                    f"id={rid}: expected kind '{expected}' not in {kinds}. {comment}"
                )
            for forbidden in case.get("not_kinds", []):
                assert forbidden not in kinds, (
                    f"id={rid}: forbidden kind '{forbidden}' found in {kinds}. {comment}"
                )


class TestEntityRegressionGuard:
    """Entity mode must pass every existing positive eval case.

    Runs in default CI without embeddings.  Uses _graph_retrieve
    (which falls back to BM25 when no concepts resolve).
    """

    def test_entity_matches_all_positive_cases(self, kb, eval_config):
        for case in eval_config.get("positive", []):
            query = case["query"]
            expected = case.get("expected_ids", [])
            k = case.get("k", 10)
            any_of = case.get("any_of", False)
            min_results = case.get("min_results", 0)
            comment = case.get("comment", "")

            ids = _top_ids_entity(kb, query, k)

            if expected:
                if any_of:
                    found = [eid for eid in expected if eid in ids]
                    assert found, (
                        f"[ENTITY REGRESSION] Query '{query}': none of "
                        f"{expected} in top-{k} {ids}. {comment}"
                    )
                else:
                    missing = [eid for eid in expected if eid not in ids]
                    assert not missing, (
                        f"[ENTITY REGRESSION] Query '{query}': expected ids "
                        f"{missing} not in top-{k} {ids}. {comment}"
                    )
            if min_results:
                assert len(ids) >= min_results, (
                    f"[ENTITY REGRESSION] Query '{query}': expected >= "
                    f"{min_results} results, got {len(ids)}. {comment}"
                )

    def test_entity_matches_all_negative_cases(self, kb, eval_config):
        for case in eval_config.get("negative", []):
            query = case["query"]
            comment = case.get("comment", "")
            ids = _top_ids_entity(kb, query, 10)
            assert len(ids) == 0, (
                f"[ENTITY REGRESSION] Query '{query}': expected 0 "
                f"results but got {len(ids)}: {ids}. {comment}"
            )


def _require_cascade(mod) -> None:
    """Skip when the cascade (dense path) isn't set up locally; fail in the CI
    job that sets KB_REQUIRE_EMBEDDINGS=1, so a missing model can't pass as green."""
    if mod._search_mode() == "cascade":
        return
    reason = "Cascade search not available (missing resource embeddings or model)"
    if os.environ.get("KB_REQUIRE_EMBEDDINGS") == "1":
        pytest.fail(f"{reason}; KB_REQUIRE_EMBEDDINGS=1 requires it. "
                    "Run `python scripts/mcp_server.py --download-embed-model` first.")
    pytest.skip(reason)


def _top_ids_cascade(mod, query, n=10):
    """Top-k ids from query_kb's default search (cascade)."""
    resources = json.loads(mod.RESOURCES_FILE.read_text(encoding="utf-8"))
    fused = mod._fused_retrieve(query, resources, mod._load_graph(), n, strategy="cascade")
    return [it["id"] for it in fused]


@pytest.mark.embeddings
class TestCascadePositiveQueries:
    """Positive queries against query_kb's default cascade search."""

    def test_cascade_positive_queries(self, kb, eval_config):
        _require_cascade(kb)

        for case in eval_config.get("cascade_positive", []):
            query = case["query"]
            expected = case.get("expected_ids", [])
            k = case.get("k", 10)
            any_of = case.get("any_of", False)
            comment = case.get("comment", "")

            ids = _top_ids_cascade(kb, query, k)

            if expected:
                if any_of:
                    found = [eid for eid in expected if eid in ids]
                    assert found, (
                        f"Query '{query}': none of {expected} in top-{k} {ids}. "
                        f"{comment}"
                    )
                else:
                    missing = [eid for eid in expected if eid not in ids]
                    assert not missing, (
                        f"Query '{query}': expected ids {missing} not in top-{k} {ids}. "
                        f"{comment}"
                    )


@pytest.mark.embeddings
class TestCascadeNegativeQueries:
    """Negative queries against the cascade: the dense path must abstain too."""

    def test_cascade_negative_queries(self, kb, eval_config):
        _require_cascade(kb)

        for case in eval_config.get("cascade_negative", []):
            query = case["query"]
            comment = case.get("comment", "")
            ids = _top_ids_cascade(kb, query, 10)
            assert len(ids) == 0, (
                f"Query '{query}': expected 0 results but got {len(ids)}: {ids}. "
                f"{comment}"
            )


class TestEntityNaturalLanguage:
    """Natural-language queries in entity mode (no embeddings)."""

    def test_entity_positive(self, kb, eval_config):
        kb._skip_embeddings = True
        try:
            for case in eval_config.get("entity_positive", []):
                ids = _top_ids_entity(kb, case["query"], case.get("k", 10))
                missing = [e for e in case["expected_ids"] if e not in ids]
                if case.get("any_of"):
                    missing = [] if len(missing) < len(case["expected_ids"]) else missing
                assert not missing, (
                    f"Query '{case['query']}': {missing} not in top-"
                    f"{case.get('k', 10)} {ids}. {case.get('comment', '')}"
                )
        finally:
            kb._skip_embeddings = False

    def test_weak_match_not_high_confidence(self, kb, eval_config):
        kb._skip_embeddings = True
        try:
            for case in eval_config.get("weak_match", []):
                out = kb.query_kb(query=case["query"], max_results=10)
                assert "confidence: high" not in out, (
                    f"Query '{case['query']}' labelled a result high "
                    f"confidence:\n{out[:1500]}"
                )
        finally:
            kb._skip_embeddings = False


class TestSearchModeHonesty:
    """search_mode must say 'cascade' only when the model really loads."""

    def test_mode_is_entity_when_model_unavailable(self, kb, monkeypatch):
        monkeypatch.setattr(kb, "_get_embed_model", lambda: None)
        assert kb._search_mode() == "entity"


class TestNormalization:
    def test_stem_inflections_converge(self, kb):
        for group in (["evaluate", "evaluation", "evaluating"],
                      ["secure", "security"],
                      ["protect", "protection"],
                      ["database", "databases"]):
            stems = {kb._stem_en(w) for w in group}
            assert len(stems) == 1, f"{group} -> {stems}"



@pytest.mark.benchmark
def test_benchmark_runs_and_graph_is_not_worse_than_bm25():
    """Smoke test for scripts/benchmark_retrieval.py, and the reason the graph
    machinery exists: on the golden queries it must not rank worse than
    plain BM25."""
    import benchmark_retrieval as b
    rows = {r["mode"]: r for r in b.benchmark(("bm25", "graph"))}
    for mode in ("bm25", "graph"):
        r = rows[mode]
        assert r["available"] and r["cases"] > 0 and r["negatives"] > 0
        assert 0 <= r["mrr@10"] <= 1 and r["p50_ms"] > 0
    assert rows["graph"]["mrr@10"] >= rows["bm25"]["mrr@10"]
    assert "| graph |" in b.to_markdown(list(rows.values()))
