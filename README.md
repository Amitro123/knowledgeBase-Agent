# KnowledgeBase Agent

A personal technical-link knowledge base for AI resources — tools, research papers, tutorials, news, and references — synced automatically from a Google Sheet.

## Project status

This is a personal knowledge-base project and a portfolio/reference implementation.

It is publicly viewable for learning and reference purposes.
It is not a hosted product and does not include guaranteed support,
production deployment guidance, or a commercial-use license.

## Graph View

The site draws the knowledge base as a graph of **branches**, **topics** and **resources**:

- **Branch** (green hub) — one per sheet tab, e.g. "Repos in github", "Tools", "RAG".
- **Topic** (blue) — the row's Category text, inside its branch, e.g. Tools › agent framework.
- **Resource** (orange) — one link.

Each branch is its own cluster: topics ring the hub and their resources fan out around them. The overview shows branches and topics; click a branch to open its resources. A resource that sits on several tabs appears in each of those branches. Search, a **GitHub repos only** filter, per-branch visibility and "Expand all" are in the left sidebar; the right panel lists the selected node's contents and its id (the same id the MCP tools use).

![Graph overview: one cluster per sheet tab](docs/graph.png)

Opening a branch (here **Tools**) fans out its topics and their links; the right panel lists the branch's contents:

![Tools branch opened: topics around the hub, links around each topic](docs/graph-branch.png)

## End-to-End Flow

![Process flow: repo URL → Sheet card → sync action → site graph → MCP query](docs/flow.png)

You share a GitHub URL, and a card is added to the Google Sheet (each tab becomes a branch). A GitHub Action syncs the sheet to `data/resources.json` and `data/graph.json`, GitHub Pages renders the graph, and the read-only MCP server lets an agent walk the same graph. The sheet stays the source of truth.

## How It Works

```
Google Sheet (source of truth)
  ↓  GitHub Action (every 30 min / manual trigger)
  ↓  scripts/sync_sheets.py
  ↓
data/resources.json  — one entry per URL, with its (tab, Category) placements
  ↓  scripts/build_graph.py
data/graph.json      — branch → topic → resource graph
  ↓                         ↓
index.html (Pages)        scripts/mcp_server.py (agent tools)
```

1. **Edit the Google Sheet** — add or update rows in any tab (each tab becomes a branch, the Category column its topic).
2. **GitHub Action** runs every 30 minutes, on manual trigger, and right after the sync/graph code changes on `main`, and writes `data/resources.json` and `data/graph.json`.
3. **GitHub Pages** renders the data automatically — no build step needed.

### Graph model (`data/graph.json`)

| Node | id | Comes from |
| --- | --- | --- |
| Branch | `branch:<tab-slug>` | a sheet tab (empty tabs included) |
| Topic | `topic:<tab-slug>/<topic-slug>` | the Category text of rows in that tab |
| Resource | `resource:<id>` | a URL (deduplicated across tabs); `github_repo` = `owner/repo` when the link is a GitHub project |

Edges: `HAS_TOPIC` (branch → topic), `HAS_RESOURCE` (topic → resource, or branch → resource for rows without a Category). Topics are scoped to their branch on purpose: generic values like "tool" appear on many tabs, and merging them would tie every branch to every other. Whether a resource is a GitHub project comes from its URL, not from the "Repos in github" tab, so the GitHub filter and `list_github_repos` cover repos filed on any tab. Rebuild offline with `python scripts/build_graph.py`.

## Sheet Structure

| Column           | JSON Field           | Description               |
| ---------------- | -------------------- | ------------------------- |
| Date             | `created` / `added_at` | Date added. Optional: rows without it get `added_at` = the day the sync first saw the link (`date_source: "first_seen"`, kept in `data/first_seen.json`), shown as "First seen" on the site |
| Link             | `url`                | Link to the resource      |
| Name/Author      | `title`              | Resource name or author   |
| Function/Summary | `summary`            | Short description         |
| Category         | `category` + topic   | Free text; becomes the resource's topic in the graph (`category` keeps the old tool/tutorial/… mapping) |
| Review/Notes     | `notes`              | Detailed notes            |

The tab name (e.g. "RAG", "MCP", "Security") becomes the branch, and a tag, on every resource in that tab.

## Project Layout

```
├── .github/workflows/
│   └── sync-sheets.yml            ← GitHub Action (Sheet → JSON)
├── data/resources.json            ← Auto-managed data file
├── data/graph.json                ← Auto-managed branch/topic graph
├── data/concept_embeddings.json   ← Optional: multilingual concept embeddings
├── data/first_seen.json           ← Auto-managed: first sync date per URL
├── scripts/
│   ├── sync_sheets.py             ← Sync script (Sheet → JSON)
│   ├── build_graph.py             ← resources.json → graph.json
│   ├── test_build_graph.py        ← Graph builder tests
│   ├── requirements-sheets.txt    ← Python dependencies for sync
│   ├── test_sync_sheets.py        ← Unit tests for field mapping
│   ├── mcp_server.py              ← Read-only MCP server (optional)
│   ├── build_embeddings.py        ← Precompute multilingual concept embeddings
│   ├── requirements-mcp.txt       ← Dependencies for MCP server
│   ├── requirements-embeddings.txt← Optional: fastembed + numpy for entity-hybrid
│   ├── test_mcp_server.py         ← MCP server tests
│   ├── check_link.py              ← Pre-flight link check for the capture skill
│   ├── test_check_link.py         ← Link check tests
│   ├── capture.py                 ← (legacy) Obsidian enrichment script
│   └── requirements.txt           ← (legacy) Dependencies for capture.py
├── skills/knowledgebase-capture/  ← Agent skill: save a link to the sheet
├── skills/knowledge-base/         ← Agent skill: query the KB read-only (no MCP)
├── inbox/_TEMPLATE.md             ← (legacy) Hermes note template
├── llms.txt                       ← Auto-managed: llmstxt.org summary for AI agents
├── llms-full.txt                  ← Auto-managed: full resource listing for AI agents
├── AGENTS.md                      ← Pointers for AI agents working in this repo
└── index.html                     ← Front-end (GitHub Pages)
```

## MCP Server

A read-only MCP server (`scripts/mcp_server.py`) exposes the knowledge base as tools for Claude / Cursor. Claude Code or Cursor opened in this repository picks it up from `.mcp.json` (it asks before enabling a project server).

### Quick start — uvx, no clone

```sh
uvx --from git+https://github.com/Amitro123/knowledgeBase-Agent kb-mcp init --client claude   # or --client cursor
```

This fetches fresh data into `~/.cache/kb-mcp`, runs the self-test and
registers the server. The data refreshes itself from `main`. Details:
[`docs/agent-setup.md`](docs/agent-setup.md). For a hosted URL (web clients,
cloud agents), see [`docs/deploy-cloud-run.md`](docs/deploy-cloud-run.md).

### Development — bootstrap script

```sh
bash scripts/setup_mcp.sh          # Linux / macOS
.\scripts\setup_mcp.ps1            # Windows PowerShell
```

The script detects your environment (prefers `uv`, falls back to venv),
installs pinned dependencies, prints ready-to-paste MCP config JSON, and
runs the self-test.  If `python3 -m venv` fails (common on fresh Ubuntu),
it prints the exact OS-specific install command.  Idempotent and safe to
re-run after updates.

### Quick start (uv — no bootstrap needed)

`.mcp.json` uses [uv](https://docs.astral.sh/uv/) to auto-install dependencies in an isolated environment. No manual `pip install` or virtualenv needed:

```sh
# If you don't have uv yet:
pip install uv   # or: curl -LsSf https://astral.sh/uv/install.sh | sh

# The .mcp.json config runs this under the hood:
uv run --with-requirements scripts/requirements-mcp.txt python scripts/mcp_server.py
```

### Fallback (plain python + venv)

```sh
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r scripts/requirements-mcp.txt
python scripts/mcp_server.py     # stdio transport (default)
```

### Verify

```sh
python scripts/mcp_server.py --self-test
```

Lists tools, runs sample queries, prints version/commit, exits 0/1.

### Entity-first graph retrieval

The server uses **concept-based graph retrieval**: queries are first mapped
to concept nodes in the knowledge graph (tags, kinds, branches, topics), then
items are scored by how many resolved concepts they connect to, weighted by
concept IDF and curated-edge preference.  BM25 keyword search is used as a
secondary signal.  This means the server understands WHAT an entity is from
its tags, kinds and graph context, not just keyword overlap.

Optionally, concept-level multilingual embeddings enhance concept resolution
for queries that don't match any concept by keyword/synonym alone.  The
embedding model (`paraphrase-multilingual-MiniLM-L12-v2`, ONNX, ~220 MB) is
installed via `--with-embeddings`; without it the server falls back to
keyword/synonym concept matching, which works offline with no extra deps.

```sh
bash scripts/setup_mcp.sh --with-embeddings   # install + enable entity-hybrid
python scripts/build_embeddings.py             # regenerate after graph changes
```

The `kb_info` tool and `--self-test` report the active mode:
`search_mode: entity` (keyword/synonym only) or `entity-hybrid` (+ embeddings).

The model is downloaded once, at setup, into `~/.cache/kb-fastembed`
(override with `KB_EMBED_CACHE`); setup needs access to huggingface.co.
The server itself never downloads: if the model is not in the cache it runs
in `entity` mode and says so, instead of stalling the first query on retries.

Result `confidence` is absolute, not just relative to the top hit: `high`
needs the result to cover at least 60% of the query's terms weighted by
rarity, so a query about something the KB lacks (e.g. "secrets leakage in
coding agents") returns only `low` results rather than a confident wrong one.

### Recommended agent workflow

1. **`list_tags()`** — call once to get the full tag vocabulary and kinds with counts.
2. **Map your question to tags** — the LLM picks the relevant tags from the vocabulary.
3. **`query_by_tags(tags, kind?, mode?)`** — exact graph intersection by those tags.
4. **`get_entity(resource_id)`** — drill into any result for full detail and related items.
5. **`query_kb(query)`** — free-text fallback when you can't map to tags.

### Tools

- `list_tags(kind?, min_count?)` — list the tag vocabulary with counts and sources (curated/auto), plus available kinds. Use this first to discover what tags exist.
- `query_by_tags(tags, kind?, mode?, limit?)` — exact graph intersection: find resources matching ALL (or ANY) of the given tags. Ranked by matched-tag count, curated preference, then BM25 tie-break. Unknown tags return suggestions.
- `query_kb(query, kind?)` — entity-first graph retrieval with concept resolution, relevance scores, confidence labels, matched-concept info, entity cards with related items, and optional kind filter. Supports stemming and synonym expansion. `question` is accepted as a backward-compatible alias for `query`.
- `get_entity(resource_id)` — full entity card: kinds, tags (curated vs auto), branch, related items with shared concepts. Accepts a bare number or `resource:N`.
- `explore_concept(concept)` — explore a concept node (tag, kind, branch, topic): its member items and adjacent concepts.
- `get_resource(resource_id)` — fetch one resource by ID. Accepts a bare number (`150`) or the graph-style id (`resource:150`).
- `search_tags(query)` — search curated and auto-derived concept tags; falls back to full-text search when no tag matches.
- `get_tag(tag)` — list resources carrying a given tag, concept tag, or kind
- `list_branches()` — every branch with its resource/topic counts
- `get_branch(branch)` — a branch's topics and their resources (slug or tab title)
- `find_topic(name)` — a topic name across all branches; falls back to full-text search
- `get_node(node_id)` — any graph node (branch, topic, resource, tag, or kind) with its edges
- `list_github_repos(branch)` — every GitHub project, optionally within one branch
- `kb_info()` — server version, git commit, resource count, data timestamp, tag/kind stats

### Auto-derived concept tags and kinds

The sync pipeline deterministically derives **concept tags** from resource
text (terms and bigrams appearing in 3+ resources but <40% of the corpus)
and **kind facets** from URL/text signals (e.g. `repo` for github.com URLs,
`skill` for skill-related text).  Both are first-class graph citizens: tag
and kind nodes appear in `data/graph.json` with `HAS_TAG` / `HAS_KIND`
edges, searchable through all MCP tools.  Curated tags stay untouched;
auto-derived ones are marked `source: "auto"`.

The server never writes data. Run it via stdio or set `MCP_TRANSPORT=streamable-http` for HTTP.

## AI-Agent Access (without MCP)

The knowledge base is also available to AI agents that **cannot** run the MCP server — Claude Code, claude.ai, ChatGPT, Cursor, Perplexity, and others — via public data files and an agent skill.

### llms.txt

Following the [llmstxt.org](https://llmstxt.org/) convention, the GitHub Pages site serves:

- **llms.txt** — branches, topics, resource counts, and links to the data files: <https://amitro123.github.io/knowledgeBase-Agent/llms.txt>
- **llms-full.txt** — every resource (title — url — summary) grouped by branch/topic: <https://amitro123.github.io/knowledgeBase-Agent/llms-full.txt>

Both are regenerated automatically by the sync workflow from the same data as `resources.json` and `graph.json`.

### Agent skill

[`skills/knowledge-base/SKILL.md`](skills/knowledge-base/SKILL.md) teaches an agent how to query the KB read-only: where the files live, what the schema looks like, and ready-to-use `curl` + `jq` / Python recipes.

**Install in Claude Code** — copy the skill folder into your home or project skills directory:

```bash
# User-wide (available in every project)
cp -r skills/knowledge-base ~/.claude/skills/knowledge-base

# Or project-local
mkdir -p .claude/skills
cp -r skills/knowledge-base .claude/skills/knowledge-base
```

**Install in claude.ai** — zip the skill folder and upload it as a project knowledge file or skill attachment:

```bash
cd skills && zip -r knowledge-base.zip knowledge-base/
```

Then upload `knowledge-base.zip` in a claude.ai project's settings under Knowledge.

**Install in Cursor** — copy the skill folder into the project's `.cursor/skills/` directory:

```bash
mkdir -p .cursor/skills
cp -r skills/knowledge-base .cursor/skills/knowledge-base
```

Cursor also reads `AGENTS.md` automatically from the repository root, so the [`AGENTS.md`](AGENTS.md) in this repo already points Cursor agents at the knowledge base.

The Pages `llms.txt` URL can also be added as a **Cursor @Docs source**: in Cursor, go to Settings → Features → Docs, click "Add new doc", and paste `https://amitro123.github.io/knowledgeBase-Agent/llms.txt`.

### AGENTS.md

[`AGENTS.md`](AGENTS.md) at the repository root contains pointers to the data files and a ready-to-paste snippet for other repos. Agents that read `AGENTS.md` (Cursor, Claude Code) pick it up automatically. For other repos, copy the snippet from `AGENTS.md` into their `AGENTS.md` or `CLAUDE.md`.

### Cross-project setup

For step-by-step instructions to make the KB available in **every project** — user-level skills, global rules, MCP server, and a Claude Code `UserPromptSubmit` hook that injects KB matches into every prompt — see [`docs/agent-setup.md`](docs/agent-setup.md).

## Dependencies

Direct dependencies are pinned to exact versions in `scripts/requirements*.txt`, and Dependabot proposes updates. The sync job, which holds the Google secret and pushes to `main`, installs from `scripts/requirements-sheets.lock` with `--require-hashes`, so every package, transitive ones included, must match a recorded hash. After changing `requirements-sheets.txt`, regenerate the lock:

```sh
cd scripts
pip-compile --generate-hashes --allow-unsafe --strip-extras -o requirements-sheets.lock requirements-sheets.txt
```

The `sheets-lock-current` CI job runs that command and fails when the committed lock differs, so a
pin changed without a new lock is caught on the pull request instead of in the next sync. A
Dependabot PR that bumps `requirements-sheets.txt` fails it too: regenerate the lock on that branch
(the command above, with Python 3.13 and `pip-tools==7.7.0`) before merging.

## Setup — Sync Configuration

### 1. Create a Google Cloud Service Account

1. Go to [Google Cloud Console](https://console.cloud.google.com/).
2. Create a new project (or use an existing one).
3. Enable the **Google Sheets API** (APIs & Services → Enable APIs).
4. Create a Service Account (IAM & Admin → Service Accounts → Create).
5. Create a JSON key (Keys → Add Key → JSON) and download it.

### 2. Share the Sheet with the Service Account

Open the [spreadsheet](https://docs.google.com/spreadsheets/d/1wWktmD3QEHIlV9ct_NH_i0UQ5ceyxMrMTTidihBmoSU/edit)
and share it with the Service Account email (e.g.
`my-sa@my-project.iam.gserviceaccount.com`) — **Viewer** access is enough.

### 3. Add the Secret to GitHub

1. In the repo → Settings → Secrets and variables → Actions → New repository secret.
2. Name: `GOOGLE_SERVICE_ACCOUNT_JSON`
3. Value: paste the **entire contents** of the Service Account JSON key file.

### 4. Manual Run (Optional)

In the Actions tab → "Sync Google Sheets → resources.json + graph.json" → Run workflow.

## Local Development

```bash
export GOOGLE_SERVICE_ACCOUNT_JSON='{ ... }'
pip install -r scripts/requirements-sheets.txt
python scripts/sync_sheets.py
```

## Tests

```bash
pip install pytest -r scripts/requirements-sheets.txt -r scripts/requirements-mcp.txt
pytest scripts -v
```

## Required Secrets

| Secret                         | Description                                        |
| ------------------------------ | -------------------------------------------------- |
| `GOOGLE_SERVICE_ACCOUNT_JSON`  | Service Account JSON key for reading the spreadsheet |

## GitHub Pages

The front-end is available at: <https://amitro123.github.io/knowledgeBase-Agent/>

---

<details>
<summary>Legacy: Hermes / Obsidian capture path</summary>

The original flow used Obsidian/Hermes to write markdown notes into
`inbox/`, then `scripts/capture.py` enriched them with Claude (via
OpenRouter) and appended to `data/resources.json`.

This path is still present in the repo (`scripts/capture.py`,
`scripts/requirements.txt`, `inbox/_TEMPLATE.md`) but is no longer the
primary data source. Google Sheets is now the source of truth.

### Legacy Secrets (only needed for Obsidian capture)

| Secret              | Description                                      |
| ------------------- | ------------------------------------------------ |
| `OPENROUTER_API_KEY`| OpenRouter API key                               |
| `VAULT_READ_TOKEN`  | GitHub PAT for reading from obsidian-vault (private) |

</details>

## License

Copyright © 2026 Amit Rosen. All rights reserved.

This repository is shared for learning and reference purposes only.
Commercial use, redistribution, repackaging, and derivative works
require prior written permission.

See [LICENSE.txt](LICENSE.txt) for details.
