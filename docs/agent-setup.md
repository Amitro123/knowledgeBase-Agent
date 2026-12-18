# Agent Setup — Use the Knowledge Base in Every Project

This guide shows how to set up your AI coding agent (Cursor or Claude Code)
so it **automatically consults the knowledge base** when planning, designing,
or recommending AI/ML tools — across all your projects, not just this repo.

> **Note:** The raw GitHub URLs (`raw.githubusercontent.com/Amitro123/...`)
> and Pages URLs (`amitro123.github.io/...`) work only after the skill and
> data files are on the `main` branch.  If you're testing from a feature
> branch, clone the repo and use local file paths instead.

---

## Cursor

### 1. Install the skill (user-level, all projects)

```bash
mkdir -p ~/.cursor/skills/knowledge-base
curl -fsSL https://raw.githubusercontent.com/Amitro123/knowledgeBase-Agent/main/skills/knowledge-base/SKILL.md \
  -o ~/.cursor/skills/knowledge-base/SKILL.md
```

Cursor loads skills from `~/.cursor/skills/` at startup.  The skill is now
available in every local project.

**Windows (PowerShell):**

```powershell
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\.cursor\skills\knowledge-base"
Invoke-WebRequest -Uri "https://raw.githubusercontent.com/Amitro123/knowledgeBase-Agent/main/skills/knowledge-base/SKILL.md" `
  -OutFile "$env:USERPROFILE\.cursor\skills\knowledge-base\SKILL.md"
```

**Cloud Agents** do not read `~/.cursor/skills/` from your laptop.  To use
the skill in Cloud Agents, either commit it into each repo's
`.cursor/skills/` directory, or add the curl command to your environment's
install script in `.cursor/environment.json`.  You can also enable
**Settings → Agents → Sync Skills for Cloud Agents** to sync
`~/.cursor/skills/` to Cloud Agent VMs (this syncs only `~/.cursor/skills/`,
not `~/.agents/skills/`).

Alternative paths that also work: `~/.agents/skills/`, `~/.claude/skills/`.

### 2. Add a global User Rule

In Cursor, go to **Cursor Settings → Rules** (or **Settings → Rules** on
older versions) and add a User Rule:

```
Before planning, designing, or recommending AI/ML tools, libraries, or
frameworks, consult the knowledge base skill (knowledge-base-query) to find
reviewed resources. List any relevant KB entries with links in your plan.
If nothing relevant exists, say so explicitly.
```

### 3. Add the MCP server (optional, for richer queries)

The MCP server needs `mcp==2.3.0`.  Install it in an isolated venv:

```bash
# One-time setup
python3 -m venv ~/kb-mcp-venv
~/kb-mcp-venv/bin/pip install -r /ABSOLUTE/PATH/TO/knowledgeBase-Agent/scripts/requirements-mcp.txt
```

Create or edit `~/.cursor/mcp.json` (note: this file is read by **local**
Cursor only, not by Cloud Agents):

```json
{
  "mcpServers": {
    "knowledgebase": {
      "command": "/HOME/USER/kb-mcp-venv/bin/python3",
      "args": ["/ABSOLUTE/PATH/TO/knowledgeBase-Agent/scripts/mcp_server.py"]
    }
  }
}
```

Replace `/HOME/USER` and `/ABSOLUTE/PATH/TO` with real paths.

**Windows:** use `%USERPROFILE%\kb-mcp-venv\Scripts\python.exe` and
`%USERPROFILE%\.cursor\mcp.json`.

---

## Claude Code

### 1. Install the skill (user-level)

```bash
mkdir -p ~/.claude/skills/knowledge-base
curl -fsSL https://raw.githubusercontent.com/Amitro123/knowledgeBase-Agent/main/skills/knowledge-base/SKILL.md \
  -o ~/.claude/skills/knowledge-base/SKILL.md
```

**Windows (PowerShell):**

```powershell
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\.claude\skills\knowledge-base"
Invoke-WebRequest -Uri "https://raw.githubusercontent.com/Amitro123/knowledgeBase-Agent/main/skills/knowledge-base/SKILL.md" `
  -OutFile "$env:USERPROFILE\.claude\skills\knowledge-base\SKILL.md"
```

> Personal (`~/.claude/skills/`) skills apply only on your local machine.
> They are not available in Claude Code cloud sessions.  For cloud, commit
> the skill into the repo's `.claude/skills/` directory.

### 2. Add a user-level instruction

Append to `~/.claude/CLAUDE.md` (create it if it doesn't exist):

```markdown
## Knowledge Base

Before planning, designing, or recommending AI/ML tools, libraries, or
frameworks, consult the knowledge base. Search the data at:
https://raw.githubusercontent.com/Amitro123/knowledgeBase-Agent/main/data/resources.json

For a quick overview, fetch:
https://amitro123.github.io/knowledgeBase-Agent/llms.txt

List any relevant KB entries with links in your plan. If nothing relevant
exists, say so explicitly.
```

### 3. Add the MCP server (optional)

Install MCP dependencies in a venv first:

```bash
python3 -m venv ~/kb-mcp-venv
~/kb-mcp-venv/bin/pip install -r /ABSOLUTE/PATH/TO/knowledgeBase-Agent/scripts/requirements-mcp.txt
```

Then register the server (use the venv's Python):

```bash
claude mcp add --scope user knowledgebase -- \
  ~/kb-mcp-venv/bin/python3 /ABSOLUTE/PATH/TO/knowledgeBase-Agent/scripts/mcp_server.py
```

Replace `/ABSOLUTE/PATH/TO` with the actual path to your clone.

### 4. Install the UserPromptSubmit hook (optional)

This hook automatically searches the KB for every prompt and injects the
top matches as context before Claude processes it.

Add to `~/.claude/settings.json` (create it if it doesn't exist):

```json
{
  "hooks": {
    "UserPromptSubmit": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 /ABSOLUTE/PATH/TO/knowledgeBase-Agent/scripts/kb_prompt_hook.py"
          }
        ]
      }
    ]
  }
}
```

Replace `/ABSOLUTE/PATH/TO` with the actual path to your clone.  The hook
reads `data/resources.json` from the repo, searches for keywords from your
prompt, and returns the top 5 matches as `additionalContext`.  It uses only
the Python standard library and has a sub-second runtime.

**Noise warning:** the hook fires on *every* prompt, including ones unrelated
to AI/ML.  It uses a relevance threshold to avoid injecting context for
off-topic prompts (e.g. "fix this README typo"), but it may occasionally add
context that isn't useful.  If this bothers you, disable it and rely on the
skill alone.

The hook's output format follows the Claude Code hooks spec:

```json
{
  "hookSpecificOutput": {
    "hookEventName": "UserPromptSubmit",
    "additionalContext": "[Knowledge Base — top matches]\n- Title — url — summary [branch]"
  }
}
```

---

## Updating installed copies

To update the skill to the latest version:

```bash
# Cursor
curl -fsSL https://raw.githubusercontent.com/Amitro123/knowledgeBase-Agent/main/skills/knowledge-base/SKILL.md \
  -o ~/.cursor/skills/knowledge-base/SKILL.md

# Claude Code
curl -fsSL https://raw.githubusercontent.com/Amitro123/knowledgeBase-Agent/main/skills/knowledge-base/SKILL.md \
  -o ~/.claude/skills/knowledge-base/SKILL.md
```

The JSON data files (`resources.json`, `graph.json`) and `llms.txt` are
updated automatically every 30 minutes by the sync workflow — no manual
update needed.

---

## Zero-install fallback

If you can't install skills or MCP servers, any agent can fetch the KB
summary directly:

```
https://amitro123.github.io/knowledgeBase-Agent/llms.txt
```

Add this URL to your project's `AGENTS.md`, `CLAUDE.md`, or Cursor rules,
with an instruction like:

```markdown
Before recommending AI/ML tools, fetch and consult:
https://amitro123.github.io/knowledgeBase-Agent/llms.txt
Full data: https://raw.githubusercontent.com/Amitro123/knowledgeBase-Agent/main/data/resources.json
```

This works with any agent that can fetch URLs (ChatGPT, Perplexity,
Cursor, Claude Code, etc.).
