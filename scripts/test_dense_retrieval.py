"""Tests for the experimental dense retrieval path (KB_RETRIEVAL=fusion).

Unit tests use small fake vectors, so they run without the embedding model.
The tests at the bottom need the real model (the pytest-hybrid CI job) and
guard the "no regression" condition of the experiment.
"""

import importlib.util
import json
import os
from pathlib import Path

import pytest
import yaml

np = pytest.importorskip("numpy")

HERE = Path(__file__).resolve().parent


@pytest.fixture(scope="module")
def kb():
    spec = importlib.util.spec_from_file_location("mcp_server_dense", str(HERE / "mcp_server.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


import dense_retrieval  # noqa: E402  (sys.path holds scripts/ under pytest)
import build_resource_embeddings as bre  # noqa: E402


# ── Unit: index, RRF, builder ────────────────────────────────────────────────

def _index(vectors: dict[int, list[float]]):
    m = np.asarray(list(vectors.values()), dtype=np.float32)
    m /= np.linalg.norm(m, axis=1, keepdims=True)
    return dense_retrieval.DenseIndex(list(vectors), m, "test-model")


def test_index_ranks_by_cosine_and_applies_threshold():
    idx = _index({1: [1, 0, 0], 2: [0.8, 0.6, 0], 3: [0, 0, 1]})
    hits = idx.search([1, 0, 0], k=10, min_cos=0.5)
    assert [rid for rid, _ in hits] == [1, 2]
    assert hits[0][1] == pytest.approx(1.0) and hits[1][1] == pytest.approx(0.8)


def test_load_index_rejects_another_model(tmp_path):
    p = tmp_path / "e.json"
    p.write_text(json.dumps({"model": "other", "resources": [{"id": 1, "embedding": [1, 0]}]}))
    assert dense_retrieval.load_index(p, "test-model") is None
    assert dense_retrieval.load_index(tmp_path / "missing.json", "test-model") is None


def test_rrf_sums_reciprocal_ranks():
    fused = dict(dense_retrieval.rrf([[1, 2], [2, 3]], k=60))
    assert fused[2] == pytest.approx(1 / 62 + 1 / 61)
    assert fused[1] == pytest.approx(1 / 61) and fused[3] == pytest.approx(1 / 62)
    assert dense_retrieval.rrf([[1, 2], [2, 3]])[0][0] == 2


def test_builder_text_skips_structural_tags_and_branch_slugs():
    r = {"id": 1, "title": "https://github.com/jd/tenacity", "summary": "Retry library.",
         "tags": ["repos-in-github", "developer-tools"], "kinds": ["library"],
         "placements": [{"branch": "repos-in-github", "topic": "Dev Utilities"}]}
    text = bre.resource_text(r, {"repos-in-github"})
    assert text.startswith("jd tenacity. Retry library")
    assert "developer-tools" in text and "Dev Utilities" in text
    assert "repos-in-github" not in text


def test_builder_reuses_vectors_whose_text_did_not_change():
    resources = [{"id": 1, "title": "A", "summary": "alpha"},
                 {"id": 2, "title": "B", "summary": "beta"}]
    calls = []

    def embed(texts):
        calls.append(list(texts))
        return [[0.1] * 3 for _ in texts]

    first = bre.build(resources, None, embed)
    resources[1]["summary"] = "beta, changed"
    second = bre.build(resources, first, embed)
    assert len(calls[0]) == 2 and len(calls[1]) == 1 and "changed" in calls[1][0]
    assert second["rebuilt"] == 1


# ── Server integration with a fake index (no model needed) ───────────────────

@pytest.fixture()
def fake_dense(kb, monkeypatch):
    """A dense index where resource 74 (tenacity) matches the query vector."""
    ids = [r["id"] for r in kb._load_resources()]
    vecs = {rid: [0.0, 1.0, 0.0] for rid in ids}
    vecs[74] = [1.0, 0.0, 0.0]
    idx = _index(vecs)
    monkeypatch.setattr(kb, "_dense_index", lambda: idx)
    monkeypatch.setattr(kb, "_get_embed_model", lambda: object())
    monkeypatch.setattr(kb, "_embed_query", lambda q: [1.0, 0.0, 0.0])
    monkeypatch.setattr(kb, "_skip_embeddings", False)
    return idx


def test_dense_candidates_skip_lexical_abstention(kb, fake_dense, monkeypatch):
    # "zzqx" is in no resource: the lexical paths abstain on this query, the
    # dense path must still answer it.
    q = "automatically zzqx a flaky network call"
    assert 74 not in [r["id"] for _, r, _ in kb._search_resources(q, kb._load_resources())]
    monkeypatch.setenv("KB_RETRIEVAL", "fusion")
    out = kb.query_kb(q, max_results=3)
    assert "search_mode: fusion" in out and "id=74" in out
    assert "semantic 1.0" in out and "confidence: high" in out


def test_default_mode_ignores_dense(kb, fake_dense, monkeypatch):
    monkeypatch.delenv("KB_RETRIEVAL", raising=False)
    monkeypatch.setattr(kb, "_load_concept_embeddings", lambda: None)  # fake model can't embed
    out = kb.query_kb("automatically zzqx a flaky network call", max_results=3)
    assert "search_mode: fusion" not in out


def test_fusion_falls_back_to_graph_without_the_model(kb, monkeypatch):
    monkeypatch.setenv("KB_RETRIEVAL", "fusion")
    monkeypatch.setattr(kb, "_get_embed_model", lambda: None)
    out = kb.query_kb("agent memory", max_results=3)
    assert "search_mode: entity" in out and "fusion" not in out


def test_cascade_keeps_graph_order_when_graph_covers_the_query(kb, fake_dense):
    resources, graph = kb._load_resources(), kb._load_graph()
    kb._skip_embeddings = True
    try:
        g, _, _ = kb._graph_retrieve("agent memory", resources, graph, 20)
    finally:
        kb._skip_embeddings = False
    fused = kb._fused_retrieve("agent memory", resources, graph, 10, strategy="cascade")
    graph_ids = [r["id"] for _, r, _, _ in g]
    assert [it["id"] for it in fused][:len(graph_ids[:10])] == graph_ids[:10]


# ── Real model: the experiment's no-regression guard ─────────────────────────

def _cases(name):
    return yaml.safe_load((HERE / "eval_queries.yaml").read_text(encoding="utf-8")).get(name) or []


@pytest.fixture()
def real_dense(kb):
    if not kb._dense_available():
        if os.environ.get("KB_REQUIRE_HYBRID"):
            pytest.fail("KB_REQUIRE_HYBRID is set but the dense path is unavailable")
        pytest.skip("embedding model or resource_embeddings.json not available")
    return kb


@pytest.mark.hybrid
def test_cascade_matches_graph_on_golden_and_abstains(real_dense):
    import benchmark_retrieval as b
    rows = {r["mode"]: r for r in b.benchmark(("graph", "cascade"), "golden")}
    assert rows["cascade"]["hit@k"] >= rows["graph"]["hit@k"]
    assert rows["cascade"]["mrr@10"] >= rows["graph"]["mrr@10"] - 0.01
    assert rows["cascade"]["abstain"] == 1.0
    real_dense._skip_embeddings = False
    resources, graph = real_dense._load_resources(), real_dense._load_graph()
    for case in _cases("negative") + _cases("paraphrase_negative"):
        fused = real_dense._fused_retrieve(case["query"], resources, graph, 10,
                                           strategy="cascade")
        assert not fused, f"{case['query']!r} returned {[it['id'] for it in fused]}"
