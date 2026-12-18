# Agent Setup — Use the Knowledge Base in Every Project

This guide shows how to set up your AI coding agent (Cursor or Claude Code)
so it **automatically consults the knowledge base** when planning, designing,
or recommending AI/ML tools — across all your projects, not just this repo.

---

## Cursor

### 1. Install the skill (user-level, all projects)

```bash
mkdir -p ~/.cursor/skills/knowledge-base
curl -sL https://raw.githubusercontent.com/Amitro123/knowledgeBase-Agent/main/skills/knowledge-base/SKILL.md \
  -o ~/.cursor/skills/knowledge-base/SKILL.md
```

Cursor loads skills from `~/.cursor/skills/` at startup.  The skill is now
available in every local project.  For Cloud Agents, either commit the skill
into each repo's `.cursor/skills/` or add the curl command to your
environment's install script in `.cursor/environment.json`.

Alternative paths that also work: `~/.agents/skills/`, `~/.claude/skills/`.

### 2. Add a global User Rule

In Cursor, go to **Settings → General → Rules for AI** and add:

```
Before planning, designing, or recommending AI/ML tools, libraries, or
frameworks, consult the knowledge base skill (knowledge-base-query) to find
reviewed resources. List any relevant KB entries with links in your plan.
If nothing relevant exists, say so explicitly.
```

### 3. Add llms.txt as a @Docs source (optional)

Go to **Settings → Features → Docs**, click **Add new doc**, and paste:

```
https://amitro123.github.io/knowledgeBase-Agent/llms.txt
```

You can then use `@Docs` in chat to reference the KB overview.

### 4. Add the MCP server (optional, for richer queries)

Create or edit `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "knowledgebase": {
      "command": "python3",
      "args": ["/ABSOLUTE/PATH/TO/knowledgeBase-Agent/scripts/mcp_server.py"]
    }
  }
}
```

Replace `/ABSOLUTE/PATH/TO` with the actual path to your clone.
Requires `pip install mcp`.

---

## Claude Code

### 1. Install the skill (user-level)

```bash
mkdir -p ~/.claude/skills/knowledge-base
curl -sL https://raw.githubusercontent.com/Amitro123/knowledgeBase-Agent/main/skills/knowledge-base/SKILL.md \
  -o ~/.claude/skills/knowledge-base/SKILL.md
```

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

```bash
claude mcp add --scope user knowledgebase -- python3 /ABSOLUTE/PATH/TO/knowledgeBase-Agent/scripts/mcp_server.py
```

Replace `/ABSOLUTE/PATH/TO` with the actual path to your clone.
Requires `pip install mcp`.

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

The hook's output format follows the Claude Code hooks spec:

```json
{
  "hookSpecificOutput": {
    "hookEventName": "UserPromptSubmit",
    "additionalContext": "[Knowledge Base — top matches for this prompt]\n- Title — url — summary [branch]"
  }
}
```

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
