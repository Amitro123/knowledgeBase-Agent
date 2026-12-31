#!/usr/bin/env python3
"""Tests for the read-only MCP knowledge-base server (scripts/mcp_server.py)."""

import importlib.util
import json
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Fixture: load the module with RESOURCES_FILE pointed at a temp dir
# ---------------------------------------------------------------------------

@pytest.fixture()
def kb(tmp_path):
    """Return the mcp_server module wired to a disposable temp directory."""
    spec = importlib.util.spec_from_file_location(
        f"mcp_server_{id(tmp_path)}",
        str(Path(__file__).resolve().parent / "mcp_server.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    (tmp_path / "data").mkdir()
    seed = [
        {
            "id": 1,
            "url": "https://example.com/alpha",
            "title": "Alpha Resource about RAG",
            "summary": "First resource about retrieval augmented generation",
            "category": "tool",
            "tags": ["rag", "vector-db"],
            "source_file": "",
            "created": "2026-01-01",
            "added_at": "2026-01-01",
            "notes": "Good overview of RAG techniques",
        },
        {
            "id": 2,
            "url": "https://example.com/beta",
            "title": "Beta Agent Framework",
            "summary": "Second resource about building agents",
            "category": "research",
            "tags": ["agents", "llm"],
            "source_file": "",
            "created": "2026-02-15",
            "added_at": "2026-02-15",
            "notes": "",
        },
        {
            "id": 3,
            "url": "https://example.com/gamma",
            "title": "Gamma MCP Guide",
            "summary": "Model Context Protocol tutorial in Hebrew",
            "category": "tutorial",
            "tags": ["mcp", "agents"],
            "source_file": "",
            "created": "2026-03-01",
            "added_at": "2026-03-01",
            "notes": "מדריך מקיף בעברית",
        },
        {
            "id": 4,
            "url": "https://example.com/delta",
            "title": "Delta Vector DB",
            "summary": "Vector database comparison",
            "category": "tool",
            "tags": ["vector-db", "rag"],
            "source_file": "",
            "created": "2026-04-01",
            "added_at": "2026-04-01",
            "notes": "",
        },
    ]
    (tmp_path / "data" / "resources.json").write_text(
        json.dumps(seed, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    mod.ROOT = tmp_path
    mod.RESOURCES_FILE = tmp_path / "data" / "resources.json"
    mod.GRAPH_FILE = tmp_path / "data" / "graph.json"
    # No resource embeddings for the fake data: graph search, whatever is cached.
    mod.RESOURCE_EMBEDDINGS_FILE = tmp_path / "data" / "resource_embeddings.json"

    return mod


# ---------------------------------------------------------------------------
# query_kb
# ---------------------------------------------------------------------------

class TestQueryKb:
    def test_text_search(self, kb):
        result = kb.query_kb(question="RAG")
        assert "Alpha Resource" in result
        assert "id=1" in result

    @pytest.mark.parametrize("tool", ["query_kb", "search_tags", "explore_concept"])
    @pytest.mark.parametrize("query", ["עברית", "כלי RAG"])
    def test_hebrew_query_asks_for_english(self, kb, tool, query):
        result = getattr(kb, tool)(query)
        assert result.startswith("Search in English")
        assert "id=" not in result and "does not cover" not in result

    def test_no_results(self, kb):
        result = kb.query_kb(question="nonexistent-xyz-topic")
        assert "No relevant resources" in result or "No resources found" in result

    def test_query_param_alias(self, kb):
        """query= is the primary name; question= is a backward-compat alias."""
        result_q = kb.query_kb(query="RAG")
        result_qn = kb.query_kb(question="RAG")
        assert "Alpha Resource" in result_q
        assert "Alpha Resource" in result_qn

    def test_empty_question(self, kb):
        result = kb.query_kb(query="")
        assert "Error" in result

    def test_stop_words_only(self, kb):
        result = kb.query_kb(query="the is of")
        assert "stop words" in result

    def test_top_match_full_detail(self, kb):
        result = kb.query_kb(question="RAG retrieval")
        assert "Top match" in result
        assert "url:" in result
        assert "kinds:" in result or "category:" in result

    def test_bidirectional_match(self, kb):
        """A query keyword containing a tag word (or vice-versa) should match."""
        result = kb.query_kb(question="vector-databases")
        assert "vector-db" in result or "Vector" in result

    def test_max_results(self, kb):
        result = kb.query_kb(question="resource", max_results=2)
        lines = [l for l in result.split("\n") if l.startswith("- **id=")]
        assert len(lines) <= 2


# ---------------------------------------------------------------------------
# get_resource
# ---------------------------------------------------------------------------

class TestGetResource:
    def test_by_id(self, kb):
        result = kb.get_resource(resource_id=1)
        assert "Alpha Resource" in result
        assert "url: https://example.com/alpha" in result

    def test_not_found(self, kb):
        result = kb.get_resource(resource_id=999)
        assert "not found" in result.lower()

    def test_nearby_hint(self, kb):
        result = kb.get_resource(resource_id=5)
        assert "Nearby" in result or "not found" in result.lower()

    def test_full_detail_fields(self, kb):
        result = kb.get_resource(resource_id=1)
        assert "title:" in result
        assert "url:" in result
        assert "category:" in result
        assert "tags:" in result
        assert "summary:" in result


# ---------------------------------------------------------------------------
# search_tags
# ---------------------------------------------------------------------------

class TestSearchTags:
    def test_search_hit(self, kb):
        result = kb.search_tags(question="rag")
        assert "rag" in result.lower()

    def test_resource_count(self, kb):
        result = kb.search_tags(question="agents")
        assert "2 resources" in result

    def test_no_match(self, kb):
        result = kb.search_tags(question="nonexistent-xyz")
        assert "No tags found" in result

    def test_query_param_alias(self, kb):
        result_q = kb.search_tags(query="rag")
        result_qn = kb.search_tags(question="rag")
        assert "rag" in result_q.lower()
        assert "rag" in result_qn.lower()

    def test_empty_question(self, kb):
        result = kb.search_tags(query="")
        assert "Error" in result

    def test_bidirectional(self, kb):
        """'vector' should match tag 'vector-db' via substring."""
        result = kb.search_tags(question="vector")
        assert "vector-db" in result


# ---------------------------------------------------------------------------
# get_tag
# ---------------------------------------------------------------------------

class TestGetTag:
    def test_exact_tag(self, kb):
        result = kb.get_tag(tag="rag")
        assert "Alpha Resource" in result
        assert "Delta Vector" in result

    def test_tag_not_found(self, kb):
        result = kb.get_tag(tag="nonexistent")
        assert "No resources found" in result

    def test_similar_hint(self, kb):
        result = kb.get_tag(tag="agent")
        assert "Similar tags" in result or "agents" in result.lower()

    def test_empty_tag(self, kb):
        result = kb.get_tag(tag="")
        assert "Error" in result

    def test_case_insensitive(self, kb):
        result = kb.get_tag(tag="RAG")
        assert "Alpha Resource" in result


# ---------------------------------------------------------------------------
# Read-only invariant
# ---------------------------------------------------------------------------

class TestReadOnly:
    def test_no_write_methods(self, kb):
        """The server should not expose any mutation tools."""
        tool_names = {name for name in dir(kb) if not name.startswith("_")}
        for forbidden in ["ingest", "write_article", "lint", "log",
                          "read_article", "list_articles"]:
            assert forbidden not in tool_names, (
                f"Write tool '{forbidden}' should not exist"
            )

    def test_resources_unchanged_after_query(self, kb):
        """Querying must never modify resources.json."""
        before = kb.RESOURCES_FILE.read_text()
        kb.query_kb(question="RAG")
        kb.get_resource(resource_id=1)
        kb.search_tags(question="agents")
        kb.get_tag(tag="rag")
        after = kb.RESOURCES_FILE.read_text()
        assert before == after


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

class TestEdgeCases:
    def test_empty_kb(self, kb):
        kb.RESOURCES_FILE.write_text("[]", encoding="utf-8")
        result = kb.query_kb(query="retrieval")
        assert "No relevant resources" in result or "No resources found" in result

    def test_empty_kb_tags(self, kb):
        kb.RESOURCES_FILE.write_text("[]", encoding="utf-8")
        result = kb.search_tags(question="anything")
        assert "No tags" in result

    def test_missing_file(self, kb):
        kb.RESOURCES_FILE.unlink()
        result = kb.query_kb(query="retrieval")
        assert "No relevant resources" in result or "No resources found" in result


# ---------------------------------------------------------------------------
# Graph tools (branches / topics / nodes)
# ---------------------------------------------------------------------------

@pytest.fixture()
def kb_graph(kb):
    """kb with a graph.json written from explicit placements."""
    resources = json.loads(kb.RESOURCES_FILE.read_text(encoding="utf-8"))
    placements = {
        1: [{"branch": "rag", "topic": "RAG Tutorial"}],
        2: [{"branch": "tools", "topic": "Agent Framework"},
            {"branch": "repos-in-github", "topic": "Agent Framework"}],
        3: [{"branch": "mcp", "topic": None}],
        4: [{"branch": "rag", "topic": "Vector Database"}],
    }
    for r in resources:
        r["placements"] = placements[r["id"]]
    graph = kb.build_graph(resources, {"rag": "RAG", "tools": "Tools", "mcp": "MCP",
                                       "repos-in-github": "Repos in github",
                                       "observability": "Observability"})
    kb.GRAPH_FILE.write_text(json.dumps(graph), encoding="utf-8")
    return kb


class TestGraphTools:
    def test_list_branches(self, kb_graph):
        result = kb_graph.list_branches()
        assert "Branches (5)" in result
        assert "**RAG** (`rag`) — 2 resources, 2 topics" in result
        assert "Observability" in result

    def test_get_branch_by_title_or_slug(self, kb_graph):
        for query in ("Repos in github", "repos-in-github"):
            result = kb_graph.get_branch(branch=query)
            assert "## Repos in github" in result
            assert "Beta Agent Framework" in result

    def test_get_branch_lists_topics_and_direct_resources(self, kb_graph):
        assert "### rag tutorial" in kb_graph.get_branch(branch="rag")
        mcp = kb_graph.get_branch(branch="mcp")
        assert "### (no topic)" in mcp and "Gamma MCP Guide" in mcp

    def test_get_branch_empty_and_unknown(self, kb_graph):
        assert "no resources yet" in kb_graph.get_branch(branch="observability")
        result = kb_graph.get_branch(branch="nope")
        assert "Branch not found" in result and "tools" in result
        assert "Error" in kb_graph.get_branch(branch=" ")

    def test_find_topic_across_branches(self, kb_graph):
        result = kb_graph.find_topic(name="agent framework")
        assert "(2)" in result
        assert "in Tools" in result and "in Repos in github" in result
        assert "No topic" in kb_graph.find_topic(name="zzz")

    def test_get_node_walks_edges(self, kb_graph):
        result = kb_graph.get_node(node_id="resource:2")
        assert "Incoming (2)" in result
        assert "topic:tools/agent-framework" in result
        branch = kb_graph.get_node(node_id="branch:rag")
        assert "-[HAS_TOPIC]->" in branch
        assert "Node not found" in kb_graph.get_node(node_id="resource:999")

    def test_builds_graph_when_graph_json_missing(self, kb):
        assert not kb.GRAPH_FILE.exists()
        assert "Branches" in kb.list_branches()

    def test_list_github_repos(self, kb):
        resources = json.loads(kb.RESOURCES_FILE.read_text(encoding="utf-8"))
        resources[0]["url"] = "https://github.com/acme/alpha"
        resources[1]["url"] = "https://github.com/acme/beta/tree/main"
        for r in resources:
            r["placements"] = [{"branch": "tools" if r["id"] == 1 else "rag", "topic": "Agent Framework" if r["id"] == 1 else None}]
        kb.GRAPH_FILE.write_text(json.dumps(kb.build_graph(resources, {"tools": "Tools", "rag": "RAG"})), encoding="utf-8")
        result = kb.list_github_repos()
        assert "GitHub repositories (2)" in result
        assert "acme/alpha" in result and "Tools › agent framework" in result
        assert "acme/beta" in result
        assert "example.com" not in result
        scoped = kb.list_github_repos(branch="RAG")
        assert "(1) in RAG" in scoped and "acme/beta" in scoped and "acme/alpha" not in scoped
        assert "Branch not found" in kb.list_github_repos(branch="nope")

    def test_graph_tools_do_not_write(self, kb_graph):
        before = (kb_graph.RESOURCES_FILE.read_text(), kb_graph.GRAPH_FILE.read_text())
        kb_graph.list_branches()
        kb_graph.get_branch(branch="rag")
        kb_graph.find_topic(name="rag")
        kb_graph.get_node(node_id="branch:rag")
        kb_graph.list_github_repos()
        assert before == (kb_graph.RESOURCES_FILE.read_text(), kb_graph.GRAPH_FILE.read_text())


# ---------------------------------------------------------------------------
# Ranking regression tests (against real data/resources.json)
# ---------------------------------------------------------------------------

@pytest.fixture()
def kb_real():
    """Load mcp_server pointed at the real data/resources.json."""
    spec = importlib.util.spec_from_file_location(
        "mcp_server_real",
        str(Path(__file__).resolve().parent / "mcp_server.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not mod.RESOURCES_FILE.exists():
        pytest.skip("data/resources.json not present")
    return mod


def _top_ids(mod, query, n=10):
    """Return ordered list of resource ids from search."""
    resources = json.loads(mod.RESOURCES_FILE.read_text(encoding="utf-8"))
    results = mod._search_resources(query, resources, n)
    return [r.get("id") for _, r, _ in results]


class TestRankingRegression:
    """Ranking tests against real KB data.

    These verify that the most relevant resources surface in the top
    positions for important queries.  The expectations are based on
    actual resource content, not tuned to pass weakly.
    """

    # -- Security queries: NVIDIA/SkillSpector (id=150) top 3 --------

    def test_skill_security_top3_has_skillspector(self, kb_real):
        ids = _top_ids(kb_real, "skill security", 3)
        assert 150 in ids, f"SkillSpector (150) not in top 3: {ids}"

    def test_skill_security_top5_has_skillevaluator(self, kb_real):
        ids = _top_ids(kb_real, "skill security", 5)
        assert 162 in ids, f"SkillEvaluator (162) not in top 5: {ids}"

    def test_malicious_skills_top3(self, kb_real):
        ids = _top_ids(kb_real, "malicious skills", 3)
        assert 150 in ids, f"SkillSpector (150) not in top 3: {ids}"

    def test_prompt_injection_top3(self, kb_real):
        ids = _top_ids(kb_real, "prompt injection", 3)
        assert 150 in ids, f"SkillSpector (150) not in top 3: {ids}"

    def test_supply_chain_top3(self, kb_real):
        ids = _top_ids(kb_real, "supply chain", 3)
        assert 150 in ids, f"SkillSpector (150) not in top 3: {ids}"

    # -- Non-security sanity: "agent memory" --------

    def test_agent_memory_surfaces_memory_items(self, kb_real):
        ids = _top_ids(kb_real, "agent memory", 5)
        resources = json.loads(kb_real.RESOURCES_FILE.read_text(encoding="utf-8"))
        memory_ids = {
            r["id"] for r in resources
            # The Memory tab before the 7-tab Sheet, Agents › Memory & Context after.
            if any(p.get("branch") == "memory"
                   or (p.get("topic") or "").lower() == "memory & context"
                   for p in r.get("placements", []))
        }
        overlap = set(ids) & memory_ids
        assert len(overlap) >= 3, (
            f"Expected ≥3 memory-branch items in top 5, got {len(overlap)}: {ids}"
        )

    def test_rag_query_surfaces_rag_resources(self, kb_real):
        ids = _top_ids(kb_real, "RAG retrieval augmented generation", 5)
        resources = json.loads(kb_real.RESOURCES_FILE.read_text(encoding="utf-8"))
        rag_ids = {
            r["id"] for r in resources
            if any(
                "rag" in (p.get("branch") or "") or
                "rag" in (p.get("topic") or "").lower()
                for p in r.get("placements", [])
            )
            or any("rag" in t.lower() for t in r.get("tags", []))
        }
        overlap = set(ids) & rag_ids
        assert len(overlap) >= 2, (
            f"Expected ≥2 RAG-related items in top 5, got {len(overlap)}: {ids}"
        )

    # -- Score and matched-fields are returned --------

    def test_results_include_score_and_fields(self, kb_real):
        resources = json.loads(kb_real.RESOURCES_FILE.read_text(encoding="utf-8"))
        results = kb_real._search_resources("security", resources, 3)
        assert len(results) > 0
        score, resource, fields = results[0]
        assert isinstance(score, (int, float)) and score > 0
        assert isinstance(fields, list) and len(fields) > 0
        assert "id" in resource

    # -- query_kb output includes score info --------

    def test_query_kb_shows_score(self, kb_real):
        result = kb_real.query_kb(question="skill security")
        assert "score:" in result.lower()
        assert "matched via:" in result.lower() or "matched:" in result.lower()

    # -- get_resource accepts both id forms --------

    def test_get_resource_accepts_prefixed_id(self, kb_real):
        result = kb_real.get_resource(resource_id="resource:150")
        assert "SkillSpector" in result

    def test_get_resource_accepts_bare_int(self, kb_real):
        result = kb_real.get_resource(resource_id=150)
        assert "SkillSpector" in result


# ---------------------------------------------------------------------------
# list_tags
# ---------------------------------------------------------------------------

class TestListTags:
    def test_returns_topical_and_structural_and_kinds(self, kb_real):
        result = kb_real.list_tags()
        assert "Topical tags" in result
        assert "Structural tags" in result
        assert "Kinds:" in result
        assert "repo" in result.lower()

    def test_canonical_dedup(self, kb_real):
        """Canonical dedup: 'rag & retrieval' and 'rag' should merge."""
        result = kb_real.list_tags(min_count=1, include_all=True)
        lines = [l for l in result.split("\n") if l.startswith("- rag ")]
        assert len(lines) <= 1, f"'rag' should appear at most once: {lines}"

    def test_min_count_filter(self, kb_real):
        result_2 = kb_real.list_tags(min_count=2)
        result_10 = kb_real.list_tags(min_count=10)
        count_2 = result_2.count("\n- ")
        count_10 = result_10.count("\n- ")
        assert count_10 < count_2, "min_count=10 should return fewer tags"

    def test_kind_filter(self, kb_real):
        result = kb_real.list_tags(kind="skill")
        assert "skill" in result.lower()
        assert "Topical tags on kind" in result

    def test_kind_filter_unknown(self, kb_real):
        result = kb_real.list_tags(kind="nonexistent-xyz")
        assert "Unknown kind" in result

    def test_aliases_shown(self, kb_real):
        result = kb_real.list_tags(min_count=1, include_all=True)
        assert "aliases:" in result.lower()


# ---------------------------------------------------------------------------
# query_by_tags
# ---------------------------------------------------------------------------

class TestQueryByTags:
    def test_security_and_skills_includes_150_157_162(self, kb_real):
        """tags=[security, skills] must include 150, 157, and 162."""
        result = kb_real.query_by_tags(tags=["security", "skills"])
        assert "id=150" in result, f"SkillSpector (150) not found: {result[:300]}"
        assert "id=157" in result, f"security-audit-skill (157) not found: {result[:300]}"
        assert "id=162" in result, f"SkillEvaluator (162) not found: {result[:300]}"

    def test_security_tag_finds_items(self, kb_real):
        result = kb_real.query_by_tags(tags=["security"])
        assert "id=" in result
        assert "matched tags:" in result

    def test_alias_resolves_to_canonical(self, kb_real):
        """'rag & retrieval' should resolve to 'rag' and find items."""
        result = kb_real.query_by_tags(tags=["rag & retrieval"])
        assert "id=" in result, f"Alias 'rag & retrieval' didn't resolve: {result[:200]}"

    def test_any_mode(self, kb_real):
        result_all = kb_real.query_by_tags(tags=["security", "rag"], mode="all")
        result_any = kb_real.query_by_tags(tags=["security", "rag"], mode="any")
        count_all = result_all.count("**id=")
        count_any = result_any.count("**id=")
        assert count_any >= count_all, "ANY should return >= ALL results"

    def test_kind_filter(self, kb_real):
        result = kb_real.query_by_tags(tags=["security"], kind="mcp-server")
        assert "id=" in result or "No resources" in result

    def test_unknown_tag_gives_edit_distance_suggestions(self, kb_real):
        """'securty' (typo) should suggest 'security' via edit distance."""
        result = kb_real.query_by_tags(tags=["securty"])
        assert "did you mean" in result.lower()
        assert "security" in result.lower()

    def test_empty_tags_error(self, kb_real):
        result = kb_real.query_by_tags(tags=[])
        assert "Error" in result

    def test_matched_tags_shown(self, kb_real):
        result = kb_real.query_by_tags(tags=["rag"])
        assert "matched tags:" in result
        if "id=" in result:
            assert "rag" in result.lower()

    def test_output_format(self, kb_real):
        """Output must use the entity-card line format."""
        result = kb_real.query_by_tags(tags=["security"], limit=3)
        lines = [l for l in result.split("\n") if l.startswith("- **id=")]
        assert len(lines) > 0, "No entity-card format lines found"
        for line in lines:
            assert "**id=" in line
            assert " — " in line


class TestConceptHitScoring:
    def test_synonym_forms_count_as_one_match(self, kb_real):
        """One query word that hits several synonym/stem forms of a label is
        one match: confidence stays within the single-word ceiling
        (1.0 hit x 1.5 curated bonus x idf), whatever the number of forms."""
        import math
        kb_real._skip_embeddings = True
        resources = kb_real._load_resources()
        graph = kb_real._load_graph()
        resolved = kb_real._resolve_concepts("evaluate", graph, resources)
        assert resolved, "expected 'evaluate' to resolve to evaluation concepts"
        total = len(resources)
        for conf, _cid, cinfo in resolved:
            idf = max(math.log(total / max(cinfo["member_count"], 3)), 0.1)
            assert conf <= 1.5 * idf + 1e-3, (cinfo["node"]["label"], conf)


class TestHostedMode:
    """Data refresh, cache reset, query log and health payload (Cloud Run)."""

    def _remote(self, kb, resources):
        graph = kb.build_graph(resources)
        files = {
            "resources.json": json.dumps(resources).encode(),
            "graph.json": json.dumps(graph).encode(),
            "tag_aliases.json": b"{}",
            "synonyms.json": b"{}",
        }
        return lambda url: files[url.rsplit("/", 1)[1]]

    def test_refresh_fetches_resource_embeddings_when_present(self, kb):
        data_dir = kb.RESOURCES_FILE.parent
        resources = kb._load_resources()
        base = self._remote(kb, resources)
        emb = {"model": kb.EMBED_MODEL_NAME, "dim": 2,
               "resources": [{"id": 1, "text_sha": "x", "embedding": [1.0, 0.0]}]}
        files = {"resource_embeddings.json": json.dumps(emb).encode()}
        assert kb.refresh_data_once(
            "https://x/data", data_dir, fetch=lambda url: files.get(url.rsplit("/", 1)[1]) or base(url))
        assert json.loads((data_dir / "resource_embeddings.json").read_text())["dim"] == 2

    def test_refresh_keeps_going_without_resource_embeddings(self, kb):
        # The optional file is missing (KeyError) or built with another model.
        data_dir = kb.RESOURCES_FILE.parent
        updated = kb._load_resources() + [self._new_resource()]
        assert kb.refresh_data_once("https://x/data", data_dir, fetch=self._remote(kb, updated))
        assert not (data_dir / "resource_embeddings.json").exists()
        bad = {"resource_embeddings.json": json.dumps({"model": "other", "resources": []}).encode()}
        base = self._remote(kb, updated)
        kb.refresh_data_once("https://x/data", data_dir,
                             fetch=lambda url: bad.get(url.rsplit("/", 1)[1]) or base(url))
        assert not (data_dir / "resource_embeddings.json").exists()

    def _new_resource(self):
        return {"id": 99, "url": "https://example.com/zeta", "title": "Zeta Observability Kit",
                "summary": "Tracing for LLM apps", "tags": ["observability"],
                "notes": "", "category": "tool"}

    def test_refresh_swaps_files_and_resets_caches(self, kb):
        data_dir = kb.RESOURCES_FILE.parent
        before = kb._load_resources()
        kb._build_concept_index(kb._load_graph(), before)  # warm the cache
        assert kb._concept_index_cache is not None

        updated = before + [self._new_resource()]
        assert kb.refresh_data_once("https://x/data", data_dir, fetch=self._remote(kb, updated))
        assert len(kb._load_resources()) == len(before) + 1
        assert kb._concept_index_cache is None, "concept index must be rebuilt after a refresh"
        assert "id=99" in kb.query_kb(query="Zeta observability")
        # Same data again: nothing changes.
        assert not kb.refresh_data_once("https://x/data", data_dir, fetch=self._remote(kb, updated))

    def test_invalid_remote_data_keeps_last_good_files(self, kb):
        data_dir = kb.RESOURCES_FILE.parent
        original = kb.RESOURCES_FILE.read_bytes()
        graph_before = kb.GRAPH_FILE.read_bytes() if kb.GRAPH_FILE.exists() else None
        good = self._remote(kb, kb._load_resources() + [self._new_resource()])

        def bad(url):
            return b"[]" if url.endswith("resources.json") else good(url)

        with pytest.raises(ValueError):
            kb.refresh_data_once("https://x/data", data_dir, fetch=bad)
        assert kb.RESOURCES_FILE.read_bytes() == original
        # graph.json must not have been replaced either (all-or-nothing).
        assert (kb.GRAPH_FILE.read_bytes() if kb.GRAPH_FILE.exists() else None) == graph_before

    def test_refresher_off_when_disabled(self, kb, monkeypatch):
        monkeypatch.setenv("KB_DATA_URL", "")
        assert kb.start_data_refresher() is False
        monkeypatch.delenv("KB_DATA_URL")
        monkeypatch.setenv("KB_OFFLINE", "1")
        assert kb.start_data_refresher() is False

    def test_data_url_defaults(self, kb, monkeypatch, tmp_path):
        for var in ("KB_DATA_URL", "KB_OFFLINE", "KB_DATA_DIR"):
            monkeypatch.delenv(var, raising=False)
        # Repo checkout: its data/ is the source of truth, no refresh.
        monkeypatch.setattr(kb, "_is_repo_checkout", lambda: True)
        assert kb.data_url() == ""
        # Installed package: refresh from main.
        monkeypatch.setattr(kb, "_is_repo_checkout", lambda: False)
        assert kb.data_url() == kb.DEFAULT_DATA_URL
        monkeypatch.setenv("KB_DATA_URL", "https://mirror/data")
        assert kb.data_url() == "https://mirror/data"

    def test_installed_mode_uses_seeded_user_cache(self, kb, monkeypatch, tmp_path):
        for var in ("KB_DATA_DIR",):
            monkeypatch.delenv(var, raising=False)
        monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
        monkeypatch.setattr(kb, "_is_repo_checkout", lambda: False)
        data_dir = kb._resolve_data_dir()
        assert data_dir == tmp_path / "cache" / "kb-mcp" / "data"

        bundled = tmp_path / "pkg" / "data"
        bundled.mkdir(parents=True)
        (bundled / "resources.json").write_text('[{"id": 1, "url": "u"}]')
        monkeypatch.setattr(kb, "_HERE", tmp_path / "pkg")
        kb._seed_data_dir(data_dir)
        assert (data_dir / "resources.json").read_text() == '[{"id": 1, "url": "u"}]'
        # Never overwrites data that is already there (e.g. refreshed).
        (bundled / "resources.json").write_text("[]")
        kb._seed_data_dir(data_dir)
        assert (data_dir / "resources.json").read_text() == '[{"id": 1, "url": "u"}]'

    def test_kb_data_dir_wins(self, kb, monkeypatch, tmp_path):
        monkeypatch.setenv("KB_DATA_DIR", str(tmp_path / "custom"))
        assert kb._resolve_data_dir() == tmp_path / "custom"

    def test_query_log_line(self, kb, monkeypatch, capsys):
        monkeypatch.setenv("KB_QUERY_LOG", "1")
        kb.query_kb(query="RAG retrieval")
        kb.query_kb(query="")
        lines = [json.loads(l) for l in capsys.readouterr().err.splitlines() if l.startswith("{")]
        assert lines[0]["event"] == "query_kb" and lines[0]["outcome"] == "ok"
        assert lines[0]["results"] >= 1 and lines[0]["top_id"] == 1
        assert lines[1]["outcome"] == "empty_query"

    def test_query_log_off_by_default(self, kb, monkeypatch, capsys):
        monkeypatch.delenv("KB_QUERY_LOG", raising=False)
        kb.query_kb(query="RAG retrieval")
        assert capsys.readouterr().err == ""

    def test_health_payload(self, kb):
        payload = kb.health_payload()
        assert payload["status"] == "ok" and payload["resources"] == len(kb._load_resources())


class TestKbCli:
    def _cli(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "kb_cli_test", str(Path(__file__).resolve().parent / "kb_cli.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_launch_commands(self):
        cli = self._cli()
        assert cli.launch_command("uvx") == ["uvx", "--from", cli.GIT_SOURCE, "kb-mcp"]
        assert cli.launch_command("tool") == ["kb-mcp"]
        assert cli.launch_command("uvx", embeddings=True) == [
            "uvx", "--from", f"kb-mcp[embeddings] @ {cli.GIT_SOURCE}", "kb-mcp"]

    def test_cursor_merge_keeps_other_servers(self, tmp_path):
        cli = self._cli()
        path = tmp_path / "mcp.json"
        path.write_text('{"mcpServers": {"other": {"command": "x"}}, "theme": 1}')
        assert cli.merge_cursor_config(path, ["uvx", "a", "b"]) == "updated"
        config = json.loads(path.read_text())
        assert config["mcpServers"]["other"] == {"command": "x"} and config["theme"] == 1
        assert config["mcpServers"]["knowledgebase"] == {"command": "uvx", "args": ["a", "b"]}
        assert (tmp_path / "mcp.json.bak").exists()
        assert cli.merge_cursor_config(path, ["uvx", "a", "b"]) == "unchanged"

    def test_cursor_merge_creates_file(self, tmp_path):
        cli = self._cli()
        path = tmp_path / "new" / "mcp.json"
        assert cli.merge_cursor_config(path, ["kb-mcp"]) == "updated"
        assert json.loads(path.read_text())["mcpServers"]["knowledgebase"]["command"] == "kb-mcp"

    def test_cursor_merge_refuses_invalid_json(self, tmp_path):
        cli = self._cli()
        path = tmp_path / "mcp.json"
        path.write_text("{not json")
        with pytest.raises(SystemExit):
            cli.merge_cursor_config(path, ["kb-mcp"])
        assert path.read_text() == "{not json"

class TestRelationsAndStatus:
    def _write(self, kb, resources):
        kb.RESOURCES_FILE.write_text(json.dumps(resources), encoding="utf-8")
        if kb.GRAPH_FILE.exists():
            kb.GRAPH_FILE.unlink()
        kb._reset_caches()

    def _data(self):
        base = {"summary": "LLM evaluation framework for testing outputs", "notes": "",
                "category": "tool", "tags": ["evaluation"],
                "placements": [{"branch": "tools", "topic": "Evals"}]}
        return [
            {**base, "id": 1, "url": "https://old.io", "title": "OldEval",
             "status": "deprecated", "relations": [{"type": "superseded_by", "id": 2}]},
            {**base, "id": 2, "url": "https://new.io", "title": "NewEval",
             "relations": [{"type": "alternative_to", "id": 3}]},
            {**base, "id": 3, "url": "https://alt.io", "title": "AltEval"},
        ] + [
            {"id": 10 + i, "url": f"https://filler{i}.io", "title": f"Filler {topic}",
             "summary": f"A resource about {topic}", "notes": "", "category": "tool",
             "tags": [topic], "placements": [{"branch": "misc", "topic": topic}]}
            for i, topic in enumerate(["vector-db", "agents", "security", "mcp", "rag", "memory"])
        ]

    def test_card_shows_status_and_relations_both_ways(self, kb):
        self._write(kb, self._data())
        old = kb.get_resource(1)
        assert "status: deprecated" in old
        assert "superseded by: id=2 NewEval" in old
        new = kb.get_resource(2)
        assert "replaces: id=1 OldEval ⚠ deprecated" in new
        assert "alternatives: id=3 AltEval" in new
        alt = kb.get_resource(3)
        assert "alternatives: id=2 NewEval" in alt  # symmetric

    def test_deprecated_ranks_below_active_and_is_marked(self, kb):
        self._write(kb, self._data())
        out = kb.query_kb(query="LLM evaluation framework")
        lines = [l for l in out.splitlines() if l.startswith("- **id=")]
        assert lines, out
        ids = [int(l.split("id=")[1].split("**")[0]) for l in lines]
        assert ids[-1] == 1, ids
        old_line = next(l for l in lines if l.startswith("- **id=1**"))
        assert "⚠ deprecated" in old_line and "superseded by id=2" in old_line

    def test_no_relations_no_extra_lines(self, kb):
        out = kb.get_resource(1)
        assert "relations:" not in out and "status:" not in out


class TestSnapshotConsistency:
    def test_mismatched_resources_and_graph_are_not_swapped_in(self, kb):
        data_dir = kb.RESOURCES_FILE.parent
        before = kb._load_resources()
        original = kb.RESOURCES_FILE.read_bytes()
        newer = before + [{"id": 99, "url": "https://example.com/z", "title": "Z",
                           "summary": "", "tags": [], "notes": "", "category": "tool"}]
        files = {
            "resources.json": json.dumps(newer).encode(),        # new
            "graph.json": json.dumps(kb.build_graph(before)).encode(),  # still old (cache)
            "tag_aliases.json": b"{}",
            "synonyms.json": b"{}",
        }
        with pytest.raises(ValueError, match="different syncs"):
            kb.refresh_data_once("https://x/data", data_dir,
                                 fetch=lambda url: files[url.rsplit("/", 1)[1]])
        assert kb.RESOURCES_FILE.read_bytes() == original

    def test_matching_pair_passes(self, kb):
        resources = kb._load_resources()
        kb._check_same_snapshot(resources, kb.build_graph(resources))


def test_use_when_phrases_are_searched_and_shown(kb):
    resources = kb._load_resources()
    resources[1]["use_when"] = ["orchestrate several workers on a shared job"]
    hits = kb._search_resources("orchestrate workers", resources, 3)
    assert hits and hits[0][1]["id"] == 2 and "use_when" in hits[0][2]
    assert "use_when: orchestrate several workers" in kb._format_resource_full(resources[1])
    assert "use_when: —" in kb._format_resource_full(resources[0])


def test_stem_joins_ization_and_british_spellings(kb):
    stems = {kb._stem_en(w) for w in ("optimization", "optimize", "optimizes",
                                     "optimised", "optimisation", "optimizing")}
    assert stems == {"optimiz"}
    assert kb._stem_en("summarization") == kb._stem_en("summarize")


def test_common_word_alone_does_not_match_a_two_word_label():
    """'agent' is in most resources: on its own it must not pull in the
    'Coding Agents' tab, while 'memory' alone still matches 'Memory & Context'."""
    import mcp_server as m
    resources = m._load_resources()
    graph = m._load_graph()
    assert m._is_common_word("agent", resources)

    def labels(q):
        return {c["node"].get("label", "").lower() for _, _, c in m._resolve_concepts(q, graph, resources)}

    assert "coding agents" not in labels("how do I protect my agent from prompt injection")
    assert "coding-agents" not in labels("how do I protect my agent from prompt injection")
    assert "memory & context" in labels("agent memory")


class TestSuggestResource:
    GOOD = dict(url="https://example.org/new-tool", name="Example / new-tool",
                summary="A command-line tool that scans model outputs for leaked secrets.",
                tab="security", category="code & supply chain",
                use_when="scan model output for secrets; catch leaked API keys; audit an LLM app",
                tags="repo, cli, security")

    def test_valid_row_gives_an_issue_link(self):
        import mcp_server as m
        from urllib.parse import unquote
        out = m.suggest_resource(**self.GOOD, notes="AGPL", relations="alternative_to: 206")
        assert out.startswith("Ready. Tab: **Security**")
        link = out.split("\n")[-1]
        assert link.startswith("https://github.com/Amitro123/knowledgeBase-Agent/issues/new?title=")
        assert len(link) < 8000  # GitHub's practical URL limit
        body = unquote(link)
        assert "[KB suggestion] Example / new-tool" in body
        assert '"Category": "Code & Supply Chain"' in body  # written as tabs.json has it
        assert '"Relations": "alternative_to: 206"' in body and '"Review/Notes": "AGPL"' in body

    def test_problems_are_listed_and_no_link(self):
        import mcp_server as m
        bad = dict(self.GOOD, url="example.org", tab="Tools", use_when="one", tags="security, x")
        out = m.suggest_resource(**bad, relations="related: 1; built_on: 99999")
        assert out.startswith("Not ready") and "github.com" not in out
        for part in ("full http(s) link", "tab 'Tools' is not in the closed list",
                     "3-5 task phrases", "1-3 kinds", "relation 'related: 1'",
                     "'99999' is not in the knowledge base"):
            assert part in out, part

    def test_category_must_belong_to_the_tab(self):
        import mcp_server as m
        out = m.suggest_resource(**dict(self.GOOD, category="Skills"))
        assert "Category 'Skills' is not in tab 'Security'" in out
        assert "Guardrails & Access" in out

    def test_existing_link_is_reported_not_suggested(self):
        import mcp_server as m
        r = m._load_resources()[0]
        out = m.suggest_resource(**dict(self.GOOD, url=r["url"] + "/#top"))
        assert out.startswith(f"Already in the knowledge base as id={r['id']}")

    def test_url_normalisation_matches_the_sync(self):
        import mcp_server as m
        sync = pytest.importorskip("sync_sheets")
        for u in ("HTTPS://GitHub.com/Org/Repo/", "https://x.org/a?b=1#frag", "x.org/path", ""):
            assert m._norm_url(u) == sync.normalise_url(u)


class TestCommitOfAnInstall:
    def test_commit_comes_from_direct_url_when_there_is_no_repo(self, monkeypatch, tmp_path):
        import importlib.metadata as md
        import mcp_server as m

        class Dist:
            def read_text(self, name):
                assert name == "direct_url.json"
                return json.dumps({"url": "https://github.com/o/r",
                                   "vcs_info": {"vcs": "git", "commit_id": "abcdef1234567890"}})

        monkeypatch.setattr(md, "distribution", lambda name: Dist())
        monkeypatch.setattr(m, "ROOT", tmp_path)
        assert m._git_version() == "abcdef1"

    def test_unknown_without_repo_metadata_or_env(self, monkeypatch, tmp_path):
        import importlib.metadata as md
        import mcp_server as m

        def missing(name):
            raise md.PackageNotFoundError(name)

        monkeypatch.setattr(md, "distribution", missing)
        monkeypatch.setattr(m, "ROOT", tmp_path)
        monkeypatch.delenv("KB_COMMIT", raising=False)
        assert m._git_version() == "unknown"


class TestQueryPhrases:
    def test_red_team_is_one_phrase_ai_agents_is_not(self):
        import mcp_server as kb
        resources = kb._load_resources()
        w = kb._query_term_weights("red team AI agents", resources)
        assert "red team" in w and "red" not in w and "team" not in w
        assert "ai agents" not in w and {"ai", "agents"} <= set(w)

    def test_phrase_matches_by_stem(self):
        import mcp_server as kb
        r = {"id": 1, "title": "x", "summary": "A tool for red-teaming LLM apps."}
        assert kb._resource_has_phrase(r, "red team")
        assert not kb._resource_has_phrase({"id": 2, "title": "x", "summary": "the red sales team"}, "red team")

    def test_team_alone_is_low_confidence(self):
        import mcp_server as kb
        out = kb.query_kb(query="red team")
        rows = [ln for ln in out.splitlines() if ln.startswith("- **id=")]
        resources = {r["id"]: r for r in kb._load_resources()}
        top = int(rows[0].split("id=")[1].split("*")[0])
        assert kb._resource_has_phrase(resources[top], "red team"), rows[0]
        for ln in rows:
            if "matched via: teams" in ln and "semantic" not in ln:
                assert "confidence: low" in ln, ln


class TestPhraseFragmentPenalty:
    """Regression tests for _phrase_fragment_factor (production helper).

    PR #84 introduced phrase-aware entity ranking but the coverage ratio
    counted set-intersection size (tokens ∪ stems) instead of unique phrase
    positions.  When a word's token and stem are both in the intersection
    (e.g. "servers" and "server"), the same position was counted twice,
    defeating the penalty.  The fix counts positions, not forms.

    Every test calls the production function directly with deterministic
    inputs.  The fragment tests (< 1.0) FAIL with the original
    set-intersection count and PASS only with position counting.
    """

    @staticmethod
    def _build_args(phrase_parts: list[str]):
        """Build the phrase_parts_list, phrase_all_forms, and query_all_forms
        arguments that _graph_retrieve passes to _phrase_fragment_factor."""
        import mcp_server as kb
        phrase_all_forms: set[str] = set()
        for part in phrase_parts:
            phrase_all_forms.add(part)
            phrase_all_forms.add(kb._stem_en(part))
        query_all_forms = set(phrase_parts) | {kb._stem_en(w) for w in phrase_parts}
        return [phrase_parts], phrase_all_forms, query_all_forms

    def test_single_word_fragment_penalised(self):
        """'servers' matching only 1 of 2 phrase positions → factor 0.25."""
        import mcp_server as kb
        ppl, paf, qaf = self._build_args(["mcp", "servers"])
        factor = kb._phrase_fragment_factor("servers", ppl, paf, qaf)
        assert factor == pytest.approx(0.25), f"Expected 0.25, got {factor}"

    def test_plural_form_counts_one_position(self):
        """'server' (singular) still covers only 1 position of 'mcp servers'."""
        import mcp_server as kb
        ppl, paf, qaf = self._build_args(["mcp", "servers"])
        factor = kb._phrase_fragment_factor("server", ppl, paf, qaf)
        assert factor == pytest.approx(0.25), f"Expected 0.25, got {factor}"

    def test_full_phrase_no_penalty(self):
        """'mcp servers' covers both positions → factor 1.0."""
        import mcp_server as kb
        ppl, paf, qaf = self._build_args(["mcp", "servers"])
        factor = kb._phrase_fragment_factor("mcp servers", ppl, paf, qaf)
        assert factor == pytest.approx(1.0), f"Expected 1.0, got {factor}"

    def test_plural_full_phrase_no_penalty(self):
        """'mcp server' (singular) still covers both positions via stem."""
        import mcp_server as kb
        ppl, paf, qaf = self._build_args(["mcp", "servers"])
        factor = kb._phrase_fragment_factor("mcp server", ppl, paf, qaf)
        assert factor == pytest.approx(1.0), f"Expected 1.0, got {factor}"

    def test_vulnerability_singular_vs_plural(self):
        """Both 'vulnerability' and 'vulnerabilities' cover the same 1 position."""
        import mcp_server as kb
        ppl, paf, qaf = self._build_args(["prompt", "vulnerability"])
        for label in ("vulnerability", "vulnerabilities"):
            factor = kb._phrase_fragment_factor(label, ppl, paf, qaf)
            assert factor == pytest.approx(0.25), (
                f"'{label}' should cover 1/2 positions, got factor {factor}"
            )

    def test_injection_singular_vs_plural(self):
        """'injection' and 'injections' each cover 1 position of 'prompt injection'."""
        import mcp_server as kb
        ppl, paf, qaf = self._build_args(["prompt", "injection"])
        for label in ("injection", "injections"):
            factor = kb._phrase_fragment_factor(label, ppl, paf, qaf)
            assert factor == pytest.approx(0.25), (
                f"'{label}' should cover 1/2 positions, got factor {factor}"
            )

    def test_no_double_count_three_word_phrase(self):
        """A three-word phrase: 1-of-3 position coverage → factor ~0.11."""
        import mcp_server as kb
        ppl, paf, qaf = self._build_args(["red", "team", "tools"])
        factor = kb._phrase_fragment_factor("teams", ppl, paf, qaf)
        assert factor == pytest.approx((1 / 3) ** 2, abs=0.01), (
            f"Expected ~0.11, got {factor}"
        )

    def test_no_overlap_returns_one(self):
        """A concept whose tokens don't overlap with phrase forms is not penalised."""
        import mcp_server as kb
        ppl, paf, qaf = self._build_args(["mcp", "servers"])
        factor = kb._phrase_fragment_factor("security", ppl, paf, qaf)
        assert factor == pytest.approx(1.0), f"Expected 1.0, got {factor}"

    def test_graph_retrieve_invokes_helper_and_affects_score(self, kb):
        """End-to-end with synthetic data: _graph_retrieve calls
        _phrase_fragment_factor at least once, and the factor changes
        a resource's score.

        Corpus (8 resources): df["red"]=3, df["team"]=8, phrase_df=3,
        so _query_phrases detects "red team" (3 >= 0.5*3 and 3 < 0.5*8).
        Resource 3 is under the fragment concept "Teams" (not "Red Team")
        but contains the phrase "red team" so it passes coverage.  Its
        graph score from "Teams" is penalised (factor 0.25), producing a
        lower score than when the penalty is disabled.
        """
        base = dict(category="tool", notes="", source_file="",
                    created="2026-01-01", added_at="2026-01-01")
        resources = [
            {**base, "id": 1, "url": "https://x/1", "tags": ["red-team"],
             "title": "Red Team Toolkit",
             "summary": "Automated red team testing for LLM agents",
             "placements": [{"branch": "security", "topic": "Red Team"}]},
            {**base, "id": 2, "url": "https://x/2", "tags": ["red-team"],
             "title": "Red Team Exercise Guide",
             "summary": "How to run red team exercises against LLM applications",
             "placements": [{"branch": "security", "topic": "Red Team"}]},
            {**base, "id": 3, "url": "https://x/3", "tags": ["teams"],
             "title": "Team Red-Team Drills",
             "summary": "Run red team drills with your engineering team",
             "placements": [{"branch": "tools", "topic": "Teams"}]},
            {**base, "id": 4, "url": "https://x/4", "tags": ["teams"],
             "title": "Team Standup Bot",
             "summary": "Automate daily standup for engineering teams",
             "placements": [{"branch": "tools", "topic": "Teams"}]},
            {**base, "id": 5, "url": "https://x/5", "tags": ["teams"],
             "title": "Team Performance Dashboard",
             "summary": "Metrics and analytics for engineering teams",
             "placements": [{"branch": "tools", "topic": "Teams"}]},
            {**base, "id": 6, "url": "https://x/6", "tags": ["teams"],
             "title": "Team Chat Platform",
             "summary": "Real-time messaging for distributed teams",
             "placements": [{"branch": "tools", "topic": "Teams"}]},
            {**base, "id": 7, "url": "https://x/7", "tags": ["teams"],
             "title": "Team Wiki Builder",
             "summary": "Collaborative knowledge base for teams",
             "placements": [{"branch": "tools", "topic": "Teams"}]},
            {**base, "id": 8, "url": "https://x/8", "tags": ["teams"],
             "title": "Team Onboarding Workflow",
             "summary": "Automated onboarding workflow for new team members",
             "placements": [{"branch": "tools", "topic": "Teams"}]},
        ]
        kb.RESOURCES_FILE.write_text(json.dumps(resources), encoding="utf-8")
        graph = kb.build_graph(
            resources, {"security": "Security", "tools": "Tools"})
        kb.GRAPH_FILE.write_text(json.dumps(graph), encoding="utf-8")
        kb._reset_caches()

        wts = kb._query_term_weights("red team", resources)
        assert "red team" in wts, (
            f"Phrase 'red team' not detected in synthetic corpus: {wts}")

        call_log = []
        original = kb._phrase_fragment_factor

        def spy(*args, **kwargs):
            result = original(*args, **kwargs)
            call_log.append((args[0], result))
            return result

        kb._phrase_fragment_factor = spy
        kb._skip_embeddings = True
        try:
            results, _, _ = kb._graph_retrieve(
                "red team", resources, graph, 10)
        finally:
            kb._phrase_fragment_factor = original
            kb._skip_embeddings = False

        assert len(call_log) >= 1, (
            "_phrase_fragment_factor was never called")
        fragment_calls = [(lbl, f) for lbl, f in call_log if f < 1.0]
        assert fragment_calls, (
            f"No concept was penalised (all factors 1.0): {call_log}")

        scores = {r.get("id"): s for s, r, _, _ in results}
        assert 3 in scores, f"Resource 3 not in results: {scores}"

        kb._phrase_fragment_factor = lambda *a, **k: 1.0
        kb._skip_embeddings = True
        try:
            results_np, _, _ = kb._graph_retrieve(
                "red team", resources, graph, 10)
        finally:
            kb._phrase_fragment_factor = original
            kb._skip_embeddings = False

        scores_np = {r.get("id"): s for s, r, _, _ in results_np}
        assert scores[3] < scores_np[3], (
            f"Penalty should lower resource 3's score: "
            f"with={scores[3]}, without={scores_np[3]}"
        )


class TestShortPrefixIsNotAMatch:
    def test_open_does_not_match_openrouter(self):
        import mcp_server as kb
        words = {"open", "source"}
        assert kb._field_match_quality("openrouter", words, {kb._stem_en(w) for w in words}) == 0
        assert kb._field_match_quality("openrout", words, {kb._stem_en(w) for w in words}) == 0

    def test_cosine_only_neighbours_are_low_when_others_match_the_query(self):
        import mcp_server as kb
        out = kb.query_kb(query="OpenRouter")
        resources = {r["id"]: r for r in kb._load_resources()}
        weights = kb._query_term_weights("OpenRouter", list(resources.values()))
        for ln in (x for x in out.splitlines() if x.startswith("- **id=")):
            rid = int(ln.split("id=")[1].split("*")[0])
            if kb._weighted_coverage(resources[rid], weights) == 0:
                assert "confidence: low" in ln, ln


class TestSingleTermLiteralKeep:
    """When the query is a single term, BM25 candidates below the relative
    cutoff must still be kept if the resource literally contains the term."""

    def test_single_term_keeps_literal_matches_below_cutoff(self):
        import mcp_server as kb
        resources = kb._load_resources()
        graph = kb._load_graph()
        results, _, _ = kb._graph_retrieve("OpenRouter", resources, graph, 10)
        ids = [r.get("id") for _, r, _, _ in results]
        phrase_ids = sorted(
            r["id"] for r in resources if kb._resource_has_phrase(r, "openrouter")
        )
        missing = [eid for eid in phrase_ids if eid not in ids]
        assert not missing, (
            f"Single-term 'OpenRouter': resources {missing} contain the term "
            f"but are missing from top-{len(ids)} results {ids}"
        )

    def test_a_keyword_dense_resource_does_not_hide_literal_mentions(self):
        """One resource about the term must not push out those that only
        mention it in their notes (the keyword search has its own cutoff)."""
        import mcp_server as kb

        def res(rid, **fields):
            return {"id": rid, "url": f"https://x/{rid}", "title": f"Item {rid}",
                    "summary": "", "notes": "", "tags": [], "kinds": ["repo"],
                    "category": "tool", "placements": [], **fields}
        dense = res(1, title="Zorbium tracker", summary="Tracks zorbium spend",
                    tags=["zorbium"], notes="zorbium",
                    use_when=["track zorbium cost", "compare zorbium bills"])
        # The fillers make the term rare, as a product name is in the real KB.
        resources = [dense, res(2, notes="Also works with zorbium.")]
        resources += [res(i, notes="Something else.") for i in range(3, 63)]
        ids = [r["id"] for _, r, _ in kb._search_resources("zorbium", resources, 10)]
        assert ids == [1, 2]


class TestQueryKbOutput:
    """What query_kb shows an agent, and what a grammar word may decide."""

    @staticmethod
    def _rows(out):
        return [ln for ln in out.splitlines() if ln.startswith("- **id=")]

    def test_grammar_words_are_not_topics(self):
        import mcp_server as kb
        weights = kb._query_term_weights("turn our recorded calls into text without them",
                                         kb._load_resources())
        assert not {"into", "our", "without", "them"} & set(weights), weights

    def test_our_does_not_empty_a_query(self):
        import mcp_server as kb
        out = str(kb.query_kb("track our LLM spend"))
        assert self._rows(out), out[:400]

    def test_low_rows_below_the_top_are_short(self):
        import mcp_server as kb
        rows = self._rows(str(kb.query_kb("turn recorded phone calls into text")))
        low = [ln for ln in rows[kb.FULL_ROWS:] if "confidence: low" in ln]
        assert low, rows
        for ln in low:
            assert "score:" not in ln and "related:" not in ln, ln
        assert all("score:" in ln for ln in rows[:kb.FULL_ROWS])

    def test_brief_row_keeps_the_title_and_cuts_at_a_word(self):
        import mcp_server as kb
        row = kb._format_resource_brief({"id": 7, "title": "T", "summary": "word " * 40})
        assert row.startswith("- **id=7** — T | word") and row.endswith("word…")

    def test_each_concept_is_named_once(self):
        import mcp_server as kb
        header = kb._concept_header([(8.9, "mcp servers"), (4.8, "servers"), (4.5, "Servers"),
                                     (4.0, "vulnerability"), (2.9, "vulnerabilities")])
        assert header == "mcp servers (8.9), servers (4.8), vulnerability (4.0)"

    def test_says_how_fresh_the_data_is(self):
        import mcp_server as kb
        out = str(kb.query_kb("agent memory"))
        day = kb._load_graph()["generated_at"][:10]
        assert f"KB: {len(kb._load_resources())} resources, data from {day}" in out

    def test_entity_card_names_each_concept_once(self):
        import mcp_server as kb
        for rid in (250, 258, 260):
            line = next(ln for ln in str(kb.get_entity(rid)).splitlines()
                        if ln.startswith("matched via: "))
            names = line.removeprefix("matched via: ").split(", ")
            assert len(names) == len(set(names)), line
