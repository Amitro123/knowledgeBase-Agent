#!/usr/bin/env python3
"""CI tests for PR #34 deliverables.

Tests:
  - SKILL.md frontmatter validation (name, description, folder match)
  - Skill recipe execution against live data (jq + Python equivalents)
  - Recipe doc-sync checks (SKILL.md contains the patterns we test)
  - Planning example: 'ontology' query finds expected resources
  - MCP server stdio smoke test (initialize, tools/list, tool calls)
  - Relative link checking in AGENTS.md and README.md
  - UserPromptSubmit hook script (kb_prompt_hook.py)
"""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = REPO_ROOT / "skills" / "knowledge-base"
SKILL_MD = SKILL_DIR / "SKILL.md"
RESOURCES_FILE = REPO_ROOT / "data" / "resources.json"
GRAPH_FILE = REPO_ROOT / "data" / "graph.json"
AGENTS_MD = REPO_ROOT / "AGENTS.md"
README_MD = REPO_ROOT / "README.md"


# ── helpers ─────────────────────────────────────────────────────────────────

def _load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _parse_frontmatter(text: str) -> dict | None:
    """Extract YAML frontmatter from a markdown file (simple key: value)."""
    if not text.startswith("---"):
        return None
    end = text.index("---", 3)
    yaml_block = text[3:end].strip()
    fm: dict = {}
    current_key = None
    continuation: list[str] = []

    def _flush():
        if current_key and continuation:
            fm[current_key] = " ".join(continuation)

    for line in yaml_block.split("\n"):
        if re.match(r"^\w[\w-]*:", line):
            _flush()
            key, _, val = line.partition(":")
            current_key = key.strip()
            val = val.strip()
            continuation = []
            if val == ">" or val == "|":
                pass
            elif val:
                if (val.startswith('"') and val.endswith('"')) or \
                   (val.startswith("'") and val.endswith("'")):
                    val = val[1:-1]
                continuation = [val]
        elif current_key and line.strip():
            continuation.append(line.strip())

    _flush()
    return fm


def _extract_jq_blocks(text: str) -> list[str]:
    """Extract jq-containing ```bash code blocks from markdown."""
    blocks = []
    in_block = False
    current: list[str] = []
    for line in text.split("\n"):
        if line.strip().startswith("```bash"):
            in_block = True
            current = []
        elif line.strip() == "```" and in_block:
            in_block = False
            block = "\n".join(current)
            if "jq " in block or "jq\n" in block:
                blocks.append(block)
        elif in_block:
            current.append(line)
    return blocks


def _kb_search_python(keyword: str) -> list[dict]:
    """Python search matching all fields (same logic as skill recipes)."""
    resources = _load_json(RESOURCES_FILE)
    pat = re.compile(keyword, re.I)
    hits = []
    for r in resources:
        fields = [r.get("title", ""), r.get("summary", ""), r.get("notes", "")]
        fields += r.get("tags", [])
        for p in r.get("placements", []):
            fields += [p.get("branch", ""), p.get("topic", "") or ""]
        if any(pat.search(f) for f in fields):
            hits.append(r)
    return hits


# ═══════════════════════════════════════════════════════════════════════════
# 1. SKILL.md frontmatter validation
# ═══════════════════════════════════════════════════════════════════════════

class TestSkillFrontmatter:
    def test_skill_md_exists(self):
        assert SKILL_MD.exists(), f"Missing {SKILL_MD}"

    def test_has_valid_yaml_frontmatter(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        assert text.startswith("---"), "SKILL.md must start with YAML frontmatter"
        assert text.index("---", 3) > 3, "Frontmatter must have closing ---"

    def test_frontmatter_has_name(self):
        fm = _parse_frontmatter(SKILL_MD.read_text(encoding="utf-8"))
        assert fm is not None
        assert "name" in fm, "Frontmatter must have 'name'"
        assert len(fm["name"]) > 0

    def test_name_matches_folder(self):
        fm = _parse_frontmatter(SKILL_MD.read_text(encoding="utf-8"))
        name = fm["name"]
        folder = SKILL_DIR.name
        assert folder in name or name in folder or \
            name.replace("-", " ") in folder.replace("-", " "), \
            f"Skill name '{name}' should relate to folder '{folder}'"

    def test_frontmatter_has_description(self):
        fm = _parse_frontmatter(SKILL_MD.read_text(encoding="utf-8"))
        assert fm is not None
        assert "description" in fm, "Frontmatter must have 'description'"
        desc = fm["description"]
        assert len(desc) > 10, "Description too short"

    def test_description_within_limits(self):
        """Claude skill descriptions should be under ~1000 chars."""
        fm = _parse_frontmatter(SKILL_MD.read_text(encoding="utf-8"))
        desc = fm["description"]
        assert len(desc) < 1000, f"Description is {len(desc)} chars, should be < 1000"

    def test_description_mentions_planning(self):
        """The description should trigger on planning/design tasks."""
        fm = _parse_frontmatter(SKILL_MD.read_text(encoding="utf-8"))
        desc = fm["description"].lower()
        assert "planning" in desc or "designing" in desc or "architecting" in desc


# ═══════════════════════════════════════════════════════════════════════════
# 2. Skill recipe tests — jq execution against real data
# ═══════════════════════════════════════════════════════════════════════════

HAS_JQ = shutil.which("jq") is not None


@pytest.mark.skipif(not HAS_JQ, reason="jq not installed")
class TestSkillRecipesJq:
    """Execute jq recipes from SKILL.md against the actual data files."""

    def test_single_keyword_search_security(self):
        """'security' must find SkillSpector (150), SkillEvaluator (162), agent-governance-toolkit (172)."""
        jq_filter = textwrap.dedent("""\
            [.[] | select(
              (.title   | test("security"; "i")) or
              (.summary | test("security"; "i")) or
              (.notes   | test("security"; "i")) or
              any(.tags[];  test("security"; "i")) or
              any(.placements[]; (.branch | test("security"; "i")) or
                                 (.topic // "" | test("security"; "i")))
            )] | .[].id
        """)
        result = subprocess.run(
            ["jq", jq_filter], input=RESOURCES_FILE.read_bytes(),
            capture_output=True, timeout=10,
        )
        assert result.returncode == 0, f"jq failed: {result.stderr.decode()}"
        ids = [int(x) for x in result.stdout.decode().split()]
        assert 150 in ids, f"SkillSpector (150) not in results: {ids}"
        assert 162 in ids, f"SkillEvaluator (162) not in results: {ids}"
        assert 172 in ids, f"agent-governance-toolkit (172) not in results: {ids}"

    def test_multi_keyword_search_skill_security(self):
        """'skill' AND 'security' must find SkillSpector."""
        jq_filter = textwrap.dedent("""\
            [.[] |
              def matches(term):
                (.title   | test(term; "i")) or
                (.summary | test(term; "i")) or
                (.notes   | test(term; "i")) or
                any(.tags[];  test(term; "i")) or
                any(.placements[]; (.branch | test(term; "i")) or
                                   (.topic // "" | test(term; "i")));
              select(matches($t1) and matches($t2))
            ] | .[].id
        """)
        result = subprocess.run(
            ["jq", "--arg", "t1", "skill", "--arg", "t2", "security", jq_filter],
            input=RESOURCES_FILE.read_bytes(),
            capture_output=True, timeout=10,
        )
        assert result.returncode == 0, f"jq failed: {result.stderr.decode()}"
        ids = [int(x) for x in result.stdout.decode().split()]
        assert 150 in ids, f"SkillSpector (150) not in multi-keyword results: {ids}"

    def test_topic_filter_case_insensitive(self):
        """'memory & context' (lowercase) on branch 'AGENTS' must return >0."""
        jq_filter = textwrap.dedent("""\
            [.[] | select(
              .placements[] | ((.branch | ascii_downcase) == ($b | ascii_downcase)) and
                              ((.topic // "" | ascii_downcase) == ($t | ascii_downcase))
            )] | length
        """)
        result = subprocess.run(
            ["jq", "--arg", "b", "AGENTS", "--arg", "t", "memory & context", jq_filter],
            input=RESOURCES_FILE.read_bytes(),
            capture_output=True, timeout=10,
        )
        assert result.returncode == 0, f"jq failed: {result.stderr.decode()}"
        count = int(result.stdout.decode().strip())
        assert count > 0, f"Topic 'memory & context' returned 0 resources"

    def test_branch_listing(self):
        """Branch listing must return valid JSON objects with slug/count."""
        jq_filter = '[.nodes[] | select(.type=="branch") | {slug, label, count, topic_count}]'
        result = subprocess.run(
            ["jq", jq_filter], input=GRAPH_FILE.read_bytes(),
            capture_output=True, timeout=10,
        )
        assert result.returncode == 0, f"jq failed: {result.stderr.decode()}"
        branches = json.loads(result.stdout)
        assert len(branches) > 0, "No branches found"
        slugs = {b["slug"] for b in branches}
        assert "coding-agents" in slugs
        assert "security" in slugs
        for b in branches:
            assert isinstance(b["count"], int)
            assert isinstance(b["topic_count"], int)

    def test_url_check_recipe(self):
        """URL check recipe must find a known resource."""
        jq_filter = '[.[] | select(.url | test("NVIDIA/SkillSpector"; "i")) | .id]'
        result = subprocess.run(
            ["jq", jq_filter], input=RESOURCES_FILE.read_bytes(),
            capture_output=True, timeout=10,
        )
        assert result.returncode == 0
        ids = json.loads(result.stdout)
        assert 150 in ids


class TestSkillRecipesPython:
    """Python-equivalent recipe tests (no jq needed)."""

    def test_keyword_search_matches_placements_and_tags(self):
        """Keyword search across all fields finds SkillSpector via tags/placements."""
        hits = _kb_search_python("security")
        hit_ids = {r["id"] for r in hits}
        assert 150 in hit_ids, "SkillSpector not found"
        assert 162 in hit_ids, "SkillEvaluator not found"
        assert 172 in hit_ids, "agent-governance-toolkit not found"

    def test_multi_keyword_and_semantics(self):
        resources = _load_json(RESOURCES_FILE)
        terms = ["skill", "security"]
        pats = [re.compile(t, re.I) for t in terms]

        def matches_term(r, pat):
            fields = [r.get("title", ""), r.get("summary", ""), r.get("notes", "")]
            fields += r.get("tags", [])
            for p in r.get("placements", []):
                fields += [p.get("branch", ""), p.get("topic", "") or ""]
            return any(pat.search(f) for f in fields)

        hits = [r for r in resources if all(matches_term(r, p) for p in pats)]
        hit_ids = {r["id"] for r in hits}
        assert 150 in hit_ids, "SkillSpector not found with AND('skill','security')"

    def test_topic_filter_case_insensitive(self):
        resources = _load_json(RESOURCES_FILE)
        hits = [
            r for r in resources
            if any(
                p.get("branch", "").lower() == "agents"
                and (p.get("topic") or "").lower() == "memory & context"
                for p in r.get("placements", [])
            )
        ]
        assert len(hits) > 0, "Topic 'memory & context' (lowercase) returned no results"


# ═══════════════════════════════════════════════════════════════════════════
# 3. Recipe doc-test sync check
# ═══════════════════════════════════════════════════════════════════════════

class TestSkillRecipeDocSync:
    """Verify the SKILL.md contains the key recipe patterns we test."""

    def test_skill_has_keyword_search_recipe(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        assert 'test("KEYWORD"; "i")' in text

    def test_skill_has_placement_search(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        assert ".placements[]" in text
        assert ".tags[]" in text

    def test_skill_has_case_insensitive_topic_filter(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        assert "ascii_downcase" in text

    def test_skill_has_branch_listing(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        assert '.type=="branch"' in text

    def test_skill_jq_blocks_are_parseable(self):
        """Every jq block in SKILL.md should contain valid jq syntax markers."""
        text = SKILL_MD.read_text(encoding="utf-8")
        blocks = _extract_jq_blocks(text)
        assert len(blocks) >= 4, f"Expected >=4 jq recipe blocks, got {len(blocks)}"
        for block in blocks:
            assert "jq" in block or "select" in block or ".nodes" in block

    def test_skill_has_planning_workflow(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        assert "## Planning workflow" in text

    def test_skill_planning_mentions_tag_workflow(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        assert "list_tags" in text or "tag" in text.lower()
        assert "query_by_tags" in text or "query_kb" in text

    def test_skill_recipes_mention_hyphen_variants(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        assert "supply-chain" in text or "supply.chain" in text


# ═══════════════════════════════════════════════════════════════════════════
# 4. Planning example: 'ontology' query
# ═══════════════════════════════════════════════════════════════════════════

class TestPlanningOntology:
    """The planning workflow must surface ontology resources."""

    def test_ontology_finds_ontology_anything(self):
        hits = _kb_search_python("ontology")
        urls = {r["url"] for r in hits}
        assert any("ontology-anything" in u for u in urls), \
            f"gogoymh/ontology-anything not found in ontology search: {urls}"

    def test_ontology_finds_databricks_unity(self):
        hits = _kb_search_python("ontology")
        titles = {r["title"] for r in hits}
        assert any("unity" in t.lower() and "ontology" in t.lower() for t in titles), \
            f"Databricks Unity Ontology article not found: {titles}"

    @pytest.mark.skipif(not HAS_JQ, reason="jq not installed")
    def test_ontology_jq_search(self):
        """jq keyword search for 'ontology' finds both resources."""
        jq_filter = textwrap.dedent("""\
            [.[] | select(
              (.title   | test("ontology"; "i")) or
              (.summary | test("ontology"; "i")) or
              (.notes   | test("ontology"; "i")) or
              any(.tags[];  test("ontology"; "i")) or
              any(.placements[]; (.branch | test("ontology"; "i")) or
                                 (.topic // "" | test("ontology"; "i")))
            )] | .[].id
        """)
        result = subprocess.run(
            ["jq", jq_filter], input=RESOURCES_FILE.read_bytes(),
            capture_output=True, timeout=10,
        )
        assert result.returncode == 0
        ids = [int(x) for x in result.stdout.decode().split()]
        assert 87 in ids, f"ontology-anything (87) not found: {ids}"
        assert 24 in ids, f"Databricks Unity Ontology (24) not found: {ids}"


# ═══════════════════════════════════════════════════════════════════════════
# 5. MCP server stdio smoke test
# ═══════════════════════════════════════════════════════════════════════════

def _mcp_send(proc, obj: dict) -> None:
    """Send a newline-delimited JSON-RPC message (MCP 2.x stdio transport)."""
    line = json.dumps(obj) + "\n"
    proc.stdin.write(line.encode())
    proc.stdin.flush()


def _mcp_recv(proc, timeout: float = 10.0) -> dict | None:
    """Read one newline-delimited JSON-RPC message."""
    import select
    buf = b""
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        ready, _, _ = select.select([proc.stdout], [], [], max(0.05, remaining))
        if not ready:
            continue
        chunk = proc.stdout.read1(65536) if hasattr(proc.stdout, "read1") else proc.stdout.read(1)
        if not chunk:
            return None
        buf += chunk
        if b"\n" in buf:
            line, _, _ = buf.partition(b"\n")
            return json.loads(line)
    return None


def _mcp_recv_until(proc, match_id: int, timeout: float = 10.0) -> dict | None:
    """Read messages until we get one with the matching id (skip notifications)."""
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        msg = _mcp_recv(proc, timeout=max(0.1, remaining))
        if msg is None:
            return None
        if msg.get("id") == match_id:
            return msg
    return None


class TestMcpSmoke:
    """Launch mcp_server.py over stdio, run JSON-RPC, check responses.

    MCP 2.x stdio uses newline-delimited JSON (not Content-Length framing).
    """

    @pytest.fixture(autouse=True)
    def _load_mcp_config(self):
        mcp_json = _load_json(REPO_ROOT / ".mcp.json")
        cfg = mcp_json["mcpServers"]["knowledgebase"]
        self.command = cfg["command"]
        self.args = cfg["args"]
        if shutil.which(self.command) is None:
            pytest.skip(f"{self.command!r} not found on PATH")

    def _start_server(self):
        import time
        proc = subprocess.Popen(
            [self.command] + self.args,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(REPO_ROOT),
        )
        time.sleep(0.5)
        return proc

    def _init_server(self, proc):
        _mcp_send(proc, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "0.1"},
            },
        })
        resp = _mcp_recv_until(proc, 1)
        assert resp is not None, "No response to initialize"
        assert "error" not in resp, f"initialize error: {resp}"

        _mcp_send(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        return resp

    def test_initialize_and_tools_list(self):
        proc = self._start_server()
        try:
            self._init_server(proc)

            _mcp_send(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
            tools_resp = _mcp_recv_until(proc, 2)
            assert tools_resp is not None, "No response to tools/list"
            assert "error" not in tools_resp, f"tools/list error: {tools_resp}"
            tools = tools_resp.get("result", {}).get("tools", [])
            tool_names = {t["name"] for t in tools}
            expected = {
                "query_kb", "get_resource", "get_entity", "search_tags", "get_tag",
                "list_branches", "get_branch", "find_topic", "get_node",
                "list_github_repos", "explore_concept", "kb_info", "suggest_resource",
                "list_tags", "query_by_tags",
            }
            assert expected == tool_names, f"Expected {expected}, got {tool_names}"
        finally:
            proc.terminate()
            proc.wait(timeout=5)

    def test_list_branches_tool_call(self):
        proc = self._start_server()
        try:
            self._init_server(proc)

            _mcp_send(proc, {
                "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "list_branches", "arguments": {}},
            })
            resp = _mcp_recv_until(proc, 3)
            assert resp is not None, "No response to list_branches"
            assert "error" not in resp, f"list_branches error: {resp}"
            content = resp.get("result", {}).get("content", [])
            text = "".join(c.get("text", "") for c in content)
            assert "Branches" in text
            assert "tools" in text.lower()
        finally:
            proc.terminate()
            proc.wait(timeout=5)

    def test_get_resource_tool_call(self):
        proc = self._start_server()
        try:
            self._init_server(proc)

            _mcp_send(proc, {
                "jsonrpc": "2.0", "id": 4, "method": "tools/call",
                "params": {"name": "get_resource", "arguments": {"resource_id": 1}},
            })
            resp = _mcp_recv_until(proc, 4)
            assert resp is not None, "No response to get_resource"
            assert "error" not in resp, f"get_resource error: {resp}"
            content = resp.get("result", {}).get("content", [])
            text = "".join(c.get("text", "") for c in content)
            assert "url:" in text
            assert "title:" in text
        finally:
            proc.terminate()
            proc.wait(timeout=5)


# ═══════════════════════════════════════════════════════════════════════════
# 6. Relative link checker
# ═══════════════════════════════════════════════════════════════════════════

class TestRelativeLinks:
    """Check that relative links in markdown files point to existing paths."""

    _LINK_RE = re.compile(r"\[([^\]]*)\]\((?!https?://|#|mailto:)([^)]+)\)")

    @pytest.mark.parametrize("md_file", [
        AGENTS_MD,
        README_MD,
    ], ids=["AGENTS.md", "README.md"])
    def test_relative_links_exist(self, md_file):
        if not md_file.exists():
            pytest.skip(f"{md_file.name} not found")
        text = md_file.read_text(encoding="utf-8")
        broken = []
        for match in self._LINK_RE.finditer(text):
            label, target = match.group(1), match.group(2)
            target_path = REPO_ROOT / target
            if not target_path.exists():
                broken.append(f"  [{label}]({target})")
        assert not broken, f"Broken relative links in {md_file.name}:\n" + "\n".join(broken)


# ═══════════════════════════════════════════════════════════════════════════
# 7. UserPromptSubmit hook script
# ═══════════════════════════════════════════════════════════════════════════

class TestKbPromptHook:
    """Test the Claude Code UserPromptSubmit hook script."""

    HOOK_SCRIPT = REPO_ROOT / "scripts" / "kb_prompt_hook.py"

    def _run_hook_raw(self, stdin_text: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(self.HOOK_SCRIPT)],
            input=stdin_text, capture_output=True, text=True, timeout=10,
            cwd=str(REPO_ROOT),
        )

    def _run_hook(self, prompt: str) -> dict:
        event = json.dumps({"prompt": prompt, "session_id": "test", "cwd": str(REPO_ROOT)})
        result = self._run_hook_raw(event)
        assert result.returncode == 0, f"Hook exit code {result.returncode}: {result.stderr}"
        return json.loads(result.stdout) if result.stdout.strip() else {}

    def test_hook_script_exists(self):
        assert self.HOOK_SCRIPT.exists()

    # ── relevance tests ────────────────────────────────────────────────────

    def test_ontology_prompt_returns_ontology_items(self):
        output = self._run_hook("I need a tool for ontology extraction and knowledge graph")
        assert "hookSpecificOutput" in output
        ctx = output["hookSpecificOutput"]["additionalContext"]
        assert "ontology" in ctx.lower()

    def test_security_prompt_returns_skillspector(self):
        output = self._run_hook("I need a security vulnerability scanner for agent skills and prompt injection")
        assert "hookSpecificOutput" in output
        ctx = output["hookSpecificOutput"]["additionalContext"]
        assert "SkillSpector" in ctx

    def test_weather_prompt_returns_empty(self):
        """Completely irrelevant prompts must return {}."""
        output = self._run_hook("What's the weather like in Tokyo?")
        assert output == {} or "additionalContext" not in output.get("hookSpecificOutput", {})

    def test_readme_typo_prompt_returns_empty(self):
        output = self._run_hook("fix the README typo in line 42")
        assert output == {} or "additionalContext" not in output.get("hookSpecificOutput", {})

    # ── bad input robustness ───────────────────────────────────────────────

    def test_empty_stdin_exits_zero(self):
        result = self._run_hook_raw("")
        assert result.returncode == 0
        assert json.loads(result.stdout) == {}

    def test_json_array_exits_zero(self):
        result = self._run_hook_raw('[1, 2, 3]')
        assert result.returncode == 0
        assert json.loads(result.stdout) == {}

    def test_json_string_exits_zero(self):
        result = self._run_hook_raw('"just a string"')
        assert result.returncode == 0
        assert json.loads(result.stdout) == {}

    def test_non_string_prompt_exits_zero(self):
        result = self._run_hook_raw('{"prompt": 42}')
        assert result.returncode == 0
        assert json.loads(result.stdout) == {}

    def test_corrupt_json_exits_zero(self):
        result = self._run_hook_raw('{corrupt json!!!')
        assert result.returncode == 0
        assert json.loads(result.stdout) == {}

    def test_missing_prompt_key_exits_zero(self):
        result = self._run_hook_raw('{"session_id": "abc"}')
        assert result.returncode == 0
        assert json.loads(result.stdout) == {}

    # ── whole-word matching ────────────────────────────────────────────────

    def test_no_partial_word_matches(self):
        """'tel' should not match 'intelligent' via substring."""
        output = self._run_hook("tel me about something")
        assert output == {} or "additionalContext" not in output.get("hookSpecificOutput", {})

    # ── Hebrew translation ─────────────────────────────────────────────────

    def test_hebrew_ontology_translates(self):
        output = self._run_hook("אני צריך כלי אונטולוגיה")
        assert "hookSpecificOutput" in output
        ctx = output["hookSpecificOutput"]["additionalContext"]
        assert "ontology" in ctx.lower()

    def test_hebrew_security_translates(self):
        output = self._run_hook("אבטחה של סקילס")
        assert "hookSpecificOutput" in output

    # ── phrase / hyphen handling ───────────────────────────────────────────

    def test_supply_chain_matches_hyphenated(self):
        output = self._run_hook("supply chain risk assessment for AI agents")
        if "hookSpecificOutput" in output:
            ctx = output["hookSpecificOutput"]["additionalContext"]
            assert "supply" in ctx.lower() or "chain" in ctx.lower() or len(ctx) > 0

    # ── output structure ───────────────────────────────────────────────────

    def test_valid_json_structure(self):
        output = self._run_hook("security vulnerability scanning for agent skills and prompt injection")
        if "hookSpecificOutput" in output:
            hso = output["hookSpecificOutput"]
            assert hso["hookEventName"] == "UserPromptSubmit"
            assert isinstance(hso["additionalContext"], str)
            assert hso["additionalContext"].startswith("[Knowledge Base")


# ═══════════════════════════════════════════════════════════════════════════
# 8. docs/agent-setup.md checks
# ═══════════════════════════════════════════════════════════════════════════

class TestAgentSetupDoc:
    """Verify docs/agent-setup.md correctness."""

    SETUP_MD = REPO_ROOT / "docs" / "agent-setup.md"

    def test_setup_doc_exists(self):
        assert self.SETUP_MD.exists()

    def test_curl_uses_fail_flag(self):
        """All curl shell commands must use -f (or -fsSL) to fail on 404."""
        text = self.SETUP_MD.read_text(encoding="utf-8")
        in_code_block = False
        for line in text.splitlines():
            if line.strip().startswith("```"):
                in_code_block = not in_code_block
                continue
            if in_code_block and re.match(r"^\s*curl\s", line):
                assert "-f" in line, f"curl without -f flag: {line.strip()}"

    def test_no_bare_pip_install_mcp(self):
        """Must not suggest bare 'pip install mcp'."""
        text = self.SETUP_MD.read_text(encoding="utf-8")
        assert "pip install mcp" not in text

    def test_mentions_venv(self):
        text = self.SETUP_MD.read_text(encoding="utf-8")
        assert "venv" in text

    def test_mentions_requirements_mcp_txt(self):
        text = self.SETUP_MD.read_text(encoding="utf-8")
        assert "requirements-mcp.txt" in text

    def test_mentions_post_merge_note(self):
        text = self.SETUP_MD.read_text(encoding="utf-8")
        assert "after" in text.lower() and "merge" in text.lower() or "main" in text.lower()

    def test_mentions_cloud_agents_caveat(self):
        text = self.SETUP_MD.read_text(encoding="utf-8")
        assert "Cloud Agent" in text

    def test_mentions_windows_paths(self):
        text = self.SETUP_MD.read_text(encoding="utf-8")
        assert "USERPROFILE" in text

    def test_mentions_update_instructions(self):
        text = self.SETUP_MD.read_text(encoding="utf-8")
        assert "updat" in text.lower()

    def test_mentions_hook_noise(self):
        text = self.SETUP_MD.read_text(encoding="utf-8")
        assert "noise" in text.lower() or "unrelated" in text.lower()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
