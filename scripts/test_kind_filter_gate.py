"""A kind filter narrows the results, never the statistics behind them.

query_kb narrows the resources by kind before searching.  The gate that drops
results when part of the query is outside the KB (_partial_topic_weights) has
to judge "outside the KB" by the whole KB, not by the narrowed list.  So do
concept resolution and the final coverage re-scoring in _graph_retrieve.
"""

import importlib.util
import json
import re
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parent / "mcp_server.py"


def _load_server(name):
    spec = importlib.util.spec_from_file_location(name, SERVER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod._skip_embeddings = True   # lexical paths only: cosine can mask the gate
    return mod


def _ids(text):
    listing = text.split("### Top match")[0]
    return [int(i) for i in re.findall(r"^- \*\*id=(\d+)", listing, re.M)]


def _resource(rid, kind, summary):
    return {"id": rid, "url": f"https://x/{rid}", "title": f"Item {rid}",
            "summary": summary, "tags": [], "kinds": [kind], "notes": "",
            "category": "tool",
            "placements": [{"branch": "stuff", "topic": "Things"}]}


def _server_with(tmp_path, resources):
    mod = _load_server("mcp_server_kind_gate")
    data = tmp_path / "data"
    data.mkdir()
    graph = mod.build_graph(resources, {"stuff": "Stuff"})
    for name, content in (("resources", resources), ("graph", graph),
                          ("tag_aliases", {}), ("synonyms", {})):
        (data / f"{name}.json").write_text(json.dumps(content), encoding="utf-8")
    mod.ROOT = tmp_path
    mod.RESOURCES_FILE = data / "resources.json"
    mod.GRAPH_FILE = data / "graph.json"
    mod.TAG_ALIASES_FILE = data / "tag_aliases.json"
    mod._SYNONYMS_FILE = data / "synonyms.json"
    mod._reset_caches()
    return mod


@pytest.fixture
def synthetic(tmp_path):
    """40 resources.  "plonk" and "wibble" are in 31 of them but in only one
    of the 4 skills; "gribble" is in repos only; "zzyzx" is nowhere."""
    resources = [_resource(1, "skill", "plonk then wibble")]
    resources += [_resource(i, "skill", "unrelated filler") for i in (2, 3, 4)]
    resources += [_resource(i, "repo", "plonk then wibble") for i in range(5, 35)]
    resources += [_resource(i, "repo", "gribble") for i in range(35, 41)]
    return _server_with(tmp_path, resources)


@pytest.fixture(scope="module")
def real():
    return _load_server("mcp_server_kind_gate_real")


def test_term_known_only_outside_the_kind_does_not_empty_the_results(synthetic):
    assert 1 in _ids(synthetic.query_kb("gribble plonk", kind="skill"))


def test_term_unknown_to_the_whole_kb_still_abstains(synthetic):
    """The unknown term must weigh what it weighs in the whole KB.  Weights
    from the 4 skills make "plonk" look rare enough to pass the gate."""
    assert _ids(synthetic.query_kb("zzyzx plonk wibble")) == []
    assert _ids(synthetic.query_kb("zzyzx plonk wibble", kind="skill")) == []


def test_bm25_and_graph_apply_the_same_gate(synthetic):
    m = synthetic
    everything = m._load_resources()
    skills = [r for r in everything if "skill" in r["kinds"]]
    for query, expected in (("gribble plonk", [1]), ("zzyzx plonk wibble", [])):
        bm25 = m._search_resources(query, skills, 10, corpus=everything)
        graph, _, _ = m._graph_retrieve(query, skills, m._load_graph(), 10,
                                        "skill", corpus=everything)
        assert [r["id"] for _, r, _ in bm25] == expected
        assert [r["id"] for _, r, _, _ in graph] == expected


def test_memo_keeps_corpora_apart(synthetic):
    m = synthetic
    everything = m._load_resources()
    skills = [r for r in everything if "skill" in r["kinds"]]
    with m._memo_scope():
        alone = m._search_resources("gribble plonk", skills, 10)
        in_kb = m._search_resources("gribble plonk", skills, 10, corpus=everything)
    assert not alone and in_kb


def test_reported_query_finds_security_skills(real):
    """The query that exposed the regression."""
    ids = _ids(real.query_kb("testing verification debugging code review security",
                             kind="skill"))
    assert 150 in ids, ids


@pytest.mark.parametrize("query", [
    "weather forecast",
    "xyzzy frobnicator qwplm",
    "sourdough testing security",
    "kubernetes helm chart deployment yaml manifests pod scaling",
])
def test_kind_filter_does_not_weaken_abstention(real, query):
    if _ids(real.query_kb(query)):
        pytest.skip("the KB now covers this query")
    kinds = sorted({k for r in real._load_resources() for k in r["kinds"]})
    answered = {k: ids for k in kinds if (ids := _ids(real.query_kb(query, kind=k)))}
    assert not answered


def test_phrase_formed_only_inside_the_kind_does_not_drop_results(tmp_path):
    """Among the skills, "plonk" occurs only in "plonk wibble", which there
    looks like a fixed phrase; in the whole KB the two words are independent.
    Skills with just "wibble" must keep their partial coverage."""
    resources = [_resource(1, "skill", "plonk wibble"),
                 _resource(2, "skill", "wibble"), _resource(3, "skill", "wibble")]
    resources += [_resource(i, "repo", "plonk") for i in range(4, 14)]
    resources += [_resource(i, "repo", "unrelated filler") for i in range(14, 41)]
    for r in resources[:3]:
        r["tags"] = ["wibble"]
    m = _server_with(tmp_path, resources)
    assert {1, 2, 3} <= set(_ids(m.query_kb("plonk wibble", kind="skill")))


def test_query_resolves_to_the_same_concepts_under_a_kind_filter(real):
    everything = real._load_resources()
    skills = [r for r in everything if "skill" in r["kinds"]]
    query, graph = "secrets leakage in coding agents", real._load_graph()
    _, unfiltered, _ = real._graph_retrieve(query, everything, graph, 10)
    _, filtered, _ = real._graph_retrieve(query, skills, graph, 10, "skill",
                                          corpus=everything)
    assert filtered == unfiltered


@pytest.mark.parametrize("query, kind", [
    ("vector database for semantic search", "library"),
    ("secrets leakage in coding agents", "skill"),
])
def test_filter_keeps_the_hits_of_its_kind(real, query, kind):
    kinds = {r["id"]: r["kinds"] for r in real._load_resources()}
    expected = {i for i in _ids(real.query_kb(query)) if kind in kinds[i]}
    assert expected <= set(_ids(real.query_kb(query, kind=kind)))
