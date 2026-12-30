"""explore_concept opens the concept it was asked for."""

import importlib.util
import json
from pathlib import Path

import pytest


def _resource(rid, *tags):
    return {"id": rid, "url": f"https://x/{rid}", "title": f"Item {rid}",
            "summary": "", "tags": list(tags), "kinds": ["repo"], "notes": "",
            "placements": [{"branch": "stuff", "topic": "Things"}]}


@pytest.fixture
def kb(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "mcp_server_explore", Path(__file__).resolve().parent / "mcp_server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    resources = [_resource(1, "plonk"), _resource(2, "frotz"), _resource(3, "frotz")]
    resources += [_resource(i, "plonk-wibble") for i in range(4, 8)]
    files = {"resources": resources,
             "graph": mod.build_graph(resources, {"stuff": "Stuff"}),
             "tag_aliases": {},
             "synonyms": {"concept_groups": []}}
    for name, content in files.items():
        (tmp_path / f"{name}.json").write_text(json.dumps(content), encoding="utf-8")
    mod.RESOURCES_FILE = tmp_path / "resources.json"
    mod.GRAPH_FILE = tmp_path / "graph.json"
    mod.TAG_ALIASES_FILE = tmp_path / "tag_aliases.json"
    mod._SYNONYMS_FILE = tmp_path / "synonyms.json"
    mod._reset_caches()
    return mod


def _head(kb, concept):
    return kb.explore_concept(concept).splitlines()[0]


def test_exact_name_beats_a_bigger_concept_containing_it(kb):
    text = kb.explore_concept("plonk")
    assert text.startswith("## plonk (tag)")
    assert "plonk-wibble (tag, 4 resources)" in text.split("### Also matching")[1]


def test_spaces_and_hyphens_name_the_same_concept(kb):
    assert _head(kb, "plonk wibble") == _head(kb, "Plonk-Wibble") == "## plonk-wibble (tag)"


def test_real_data_opens_concepts_by_name():
    import mcp_server as real
    index = real._build_concept_index(real._load_graph(), real._load_resources())
    labels = {c["node"]["label"].lower() for c in index.values() if c["member_count"]}
    # Hebrew notes produce a few Hebrew auto tags; tools take English only.
    labels = {label for label in labels if not real._HEBREW_RE.search(label)}
    wrong = {}
    for label in sorted(labels):
        head = _head(real, label)[3:].rsplit(" (", 1)[0].lower()
        if head.replace("-", " ") != label.replace("-", " "):
            wrong[label] = head
    assert not wrong
