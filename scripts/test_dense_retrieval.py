"""Tests for the dense retrieval path and the cascade (query_kb's default search).

Unit tests use small fake vectors, so they run without the embedding model.
The tests at the bottom need the real model (the pytest-embeddings CI job) and
guard the condition the cascade was adopted on: no regression against graph.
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
    # No word of the query is in any resource: the lexical paths abstain, the
    # dense path must still answer it.
    q = "zzqx qqvw kkjp"
    assert 74 not in [r["id"] for _, r, _ in kb._search_resources(q, kb._load_resources())]
    monkeypatch.delenv("KB_RETRIEVAL", raising=False)
    out = kb.query_kb(q, max_results=3)
    assert "search_mode: cascade" in out and "id=74" in out
    assert "semantic 1.0" in out and "confidence: high" in out


def test_lexical_confidence_needs_most_words_or_a_close_meaning(kb):
    weights = {"skill": 0.35, "optimization": 0.65}
    partial = {"id": 1, "title": "Route optimization", "summary": "", "notes": ""}
    full = {"id": 2, "title": "Skill optimization", "summary": "", "notes": ""}
    in_notes = {"id": 3, "title": "Tool", "summary": "", "notes": "skill optimization"}
    assert kb._lexical_confidence(partial, weights, None) == "medium"
    assert kb._lexical_confidence(partial, weights, 0.3) == "medium"
    assert kb._lexical_confidence(partial, weights, 0.5) == "high"
    assert kb._lexical_confidence(full, weights, None) == "high"
    assert kb._lexical_confidence(in_notes, weights, 0.5) == "medium"
    assert kb._lexical_confidence(partial, {"zzqx": 1.0}, 0.5) == "low"


def test_kb_retrieval_graph_turns_dense_off(kb, fake_dense, monkeypatch):
    monkeypatch.setenv("KB_RETRIEVAL", "graph")
    out = kb.query_kb("zzqx qqvw kkjp", max_results=3)
    assert "search_mode: cascade" not in out and "id=74" not in out


def test_cascade_falls_back_to_graph_without_the_model(kb, monkeypatch):
    monkeypatch.delenv("KB_RETRIEVAL", raising=False)
    monkeypatch.setattr(kb, "_get_embed_model", lambda: None)
    out = kb.query_kb("agent memory", max_results=3)
    assert "search_mode: entity" in out and "cascade" not in out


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
        if os.environ.get("KB_REQUIRE_EMBEDDINGS"):
            pytest.fail("KB_REQUIRE_EMBEDDINGS is set but the dense path is unavailable")
        pytest.skip("embedding model or resource_embeddings.json not available")
    return kb


@pytest.mark.embeddings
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


def test_dense_alone_needs_the_higher_threshold(kb, fake_dense, monkeypatch):
    # Out-of-scope requests reach 0.45-0.52 on generic resources; with no
    # graph or BM25 support a dense candidate must clear DENSE_ALONE_MIN_COS.
    monkeypatch.delenv("KB_RETRIEVAL", raising=False)
    monkeypatch.setattr(kb, "_embed_query", lambda q: [0.5, 0.0, 0.866])  # cos 0.5 to 74, 0 to the rest
    monkeypatch.setattr(kb, "DENSE_MIN_COS", 0.45)
    monkeypatch.setattr(kb, "DENSE_ALONE_MIN_COS", 0.52)
    assert "id=74" not in kb.query_kb("zzqx qqvw kkjp", max_results=3)
    monkeypatch.setattr(kb, "DENSE_ALONE_MIN_COS", 0.45)
    assert "id=74" in kb.query_kb("zzqx qqvw kkjp", max_results=3)


def test_cascade_scores_are_relative_to_the_best_result(kb, fake_dense, monkeypatch):
    monkeypatch.delenv("KB_RETRIEVAL", raising=False)
    fused = kb._fused_retrieve("zzqx qqvw kkjp", kb._load_resources(), kb._load_graph(),
                               3, strategy="cascade")
    assert fused and fused[0]["score"] == 1.0
