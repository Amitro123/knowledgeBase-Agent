"""What query_kb says when nothing matches.

An agent acts on this text: "not covered" must be said only when it is true,
and a suggested query must find something.
"""

import importlib.util
import re
from pathlib import Path

import pytest

BROAD = "observability telemetry cost attribution finops openrouter kql"


@pytest.fixture(scope="module")
def kb():
    spec = importlib.util.spec_from_file_location(
        "mcp_server_no_match", Path(__file__).resolve().parent / "mcp_server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod._skip_embeddings = True
    return mod


def _resource(rid, summary, kind="repo"):
    return {"id": rid, "url": f"https://x/{rid}", "title": f"Item {rid}",
            "summary": summary, "tags": [], "kinds": [kind], "notes": "",
            "placements": []}


@pytest.fixture
def few():
    return [_resource(1, "plonk wibble"), _resource(2, "gribble frotz", "skill"),
            _resource(3, "filler"), _resource(4, "filler"), _resource(5, "filler")]


def _suggested(text):
    return re.findall(r"`([^`]+)`", text.split("Closest existing")[0])


def _message(kb, query, resources, kind="", searched=None):
    return kb._no_match_message(query, kind, searched or resources, resources)


def test_all_words_unknown_says_not_covered(kb, few):
    text = _message(kb, "zzyzx qwplm", few)
    assert "does not cover this topic" in text
    assert not _suggested(text)


def test_topic_list_gets_one_query_per_topic(kb, few):
    text = _message(kb, "gribble plonk zzyzx frotz wibble", few)
    assert "does not cover" not in text
    assert "Not in the KB: zzyzx." in text
    assert set(_suggested(text)) == {"plonk wibble", "gribble frotz"}


def test_mostly_unknown_query_gets_no_suggestions(kb, few):
    text = _message(kb, "zzyzx qwplm vorpal plonk wibble", few)
    assert "Not in the KB: zzyzx, qwplm, vorpal." in text
    assert not _suggested(text)


def test_sentence_gets_no_suggestions(kb, few):
    assert not _suggested(_message(kb, "the plonk wibble for my gribble frotz", few))


def test_kind_filter_is_reported_and_limits_the_suggestions(kb, few):
    skills = [r for r in few if r["kinds"] == ["skill"]] + [_resource(9, "x", "skill")]
    text = _message(kb, "gribble plonk zzyzx frotz wibble", few, "skill", skills)
    assert "Only 2 of 5 resources are kind=skill" in text
    assert "plonk wibble" not in _suggested(text)


def test_suggested_queries_find_resources(kb):
    resources = kb._load_resources()
    queries = _suggested(kb._no_match_message(BROAD, "", resources, resources))
    assert queries
    for query in queries:
        assert "- **id=" in str(kb.query_kb(query)), query


def test_query_kb_uses_the_message(kb):
    text = str(kb.query_kb("xyzzy frobnicator qwplm"))
    assert text.startswith("No relevant resources for 'xyzzy frobnicator qwplm'.")
    assert "does not cover this topic" in text
