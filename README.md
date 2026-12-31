# KnowledgeBase Agent

A personal technical-link knowledge base for AI resources — tools, research papers, tutorials, news, and references — synced automatically from a Google Sheet.

## Project status

This is a personal knowledge-base project and a portfolio/reference implementation.

It is publicly viewable for learning and reference purposes.
It does not include guaranteed support or a commercial-use license.

## Use it from an agent

**One prompt.** Paste this into Claude Code (or any agent that can run commands):

```text
Set up the AI knowledge base MCP server for me. Follow the "Quick Start"
in https://raw.githubusercontent.com/Amitro123/knowledgeBase-Agent/main/docs/agent-setup.md:
check that uv is installed, run the kb-mcp init command with embeddings for this client,
then run kb-mcp self-test and show me its result. Finally, add the "AI Knowledge Base"
snippet from that guide to this project's CLAUDE.md (or AGENTS.md).
```

**Or one command**, nothing to clone (needs [uv](https://docs.astral.sh/uv/)):

```sh
uvx --from "kb-mcp[embeddings] @ git+https://github.com/Amitro123/knowledgeBase-Agent" \
    kb-mcp init --client claude --with-embeddings   # or --client cursor
```

This fetches the latest data, downloads the embedding model once (~220 MB),
runs a self-test and registers the read-only MCP server with Claude Code or
Cursor.  Search then also matches queries worded differently from the KB
(cascade search).  The data refreshes itself from `main`.
Agents that can't run MCP can read [`llms.txt`](https://amitro123.github.io/knowledgeBase-Agent/llms.txt)
or [`resources.json`](https://raw.githubusercontent.com/Amitro123/knowledgeBase-Agent/main/data/resources.json)
(see [AI-Agent Access](#ai-agent-access-without-mcp)).

## Graph View

The site draws the knowledge base as a graph of **branches**, **topics** and **resources**:

- **Branch** (green hub) — one per sheet tab, e.g. "Agents", "MCP", "Security". Tabs and their Categories are a closed list with a one-line definition each, in [`data/tabs.json`](data/tabs.json).
- **Topic** (blue) — the row's Category, inside its branch, e.g. Agents › Memory & Context.
- **Resource** (orange) — one link.

Each branch is its own cluster: topics ring the hub and their resources fan out around them. The overview shows branches and topics; click a branch to open its resources. A resource that sits on several tabs appears in each of those branches. Search, a **GitHub repos only** filter, per-branch visibility and "Expand all" are in the left sidebar; the right panel lists the selected node's contents and its id (the same id the MCP tools use).

![Graph overview: one cluster per sheet tab](docs/graph.png)

Opening a branch (here **Coding Agents**) fans out its topics and their links; the right panel lists the branch's contents:

![Coding Agents branch opened: topics around the hub, links around each topic](docs/graph-branch.png)

## End-to-End Flow

The knowledge base exists so that a coding agent that is stuck, or new to an area, has a curated place to look before it searches the web. What it doesn't find there becomes the next thing to add:

```mermaid
flowchart TD
    subgraph use["1. An agent works on a task"]
        A["Stuck, or new to the area"] --> B["Search the KB<br/>one topic per query"]
        B --> C{"Useful result?"}
        C -->|yes| D["Adopt the idea,<br/>or propose the tool"]
        C -->|"no, after 2 searches"| E["Solve it elsewhere,<br/>finish the task"]
    end

    F["2. The gap becomes a GitHub issue<br/>[KB suggestion] or [KB gap]"]

    subgraph review["3. Weekly review"]
        G["Review agent reads the issues,<br/>the Sheet and the quality report"]
        G --> H["Numbered list of rows and fixes"]
        H --> I{"You approve<br/>by number"}
        I -->|"not approved"| J["Nothing is written"]
    end

    L["You share a link"] --> M["Capture agent<br/>checks and writes the row"]
    K[("Google Sheet<br/>source of truth")]

    subgraph publish["4. Sync and publish"]
        N["GitHub Action<br/>builds the data files"] --> V["Validate job<br/>flags bad rows, doesn't block"]
        N --> O{"Search evals pass?"}
        O -->|no| P["Not published,<br/>Sync eval issue opened"]
        O -->|yes| Q["Site, MCP server, llms.txt"]
    end

    E --> F --> G
    I -->|approved| K
    M --> K
    K --> N
    Q -.->|"the next agent finds it"| B
```

| Step | Who | What it follows |
|---|---|---|
| Search when stuck | the coding agent | [`knowledge-base`](skills/knowledge-base/SKILL.md) skill, or the MCP server |
| Report a gap | the same agent, after the task | [`knowledge-base-report`](skills/knowledge-base-report/SKILL.md) skill |
| Weekly review | a scheduled agent that can edit the Sheet (a Gemini scheduled task) | "Weekly review" in the [`knowledgebase-capture`](skills/knowledgebase-capture/SKILL.md) skill |
| Approve | you, in the chat with the review agent | |
| Save a link you share | the capture agent | [`knowledgebase-capture`](skills/knowledgebase-capture/SKILL.md) skill |
| Sync, check, publish | GitHub Actions | [How It Works](#how-it-works) |

### Decisions

| Decision | Why |
|---|---|
| **The Sheet is the only source of truth.** Agents write rows, never data files. | One place to edit, and every row passes the same checks. |
| **Nothing from an issue enters the Sheet without approval.** | A row reaches every connected agent, and its text comes from web pages. Approval is an instruction to the review agent, not a technical block; the Sheet's version history is the way back. |
| **Failed searches become issues, not pull requests.** | A gap is a question for the owner. Issues collect in one place and are handled once a week. |
| **Issues describe the need, never the project.** | The repository is public. |
| **One agent handles the suggestion issues.** | Two would add the same row twice. |
| **The review rules live in this repo**, and the scheduled task reads them from `main`. | A rule changes in one place, without editing the task. |
| **"Nothing relevant" is a valid answer.** | A wrong recommendation costs an agent more than an empty result. |
| **Search evals block publishing; row validation doesn't.** | A search regression hurts every user. One bad row shouldn't hold back the rest. |
| **English only: search, tags, evals and Sheet text.** No Hebrew support of any kind. | The users are agents, which work well in English. Hebrew support was tried, added noise and hurt precision. |

### From a link to the graph

![Process flow: repo URL → Sheet card → sync action → site graph → MCP query](docs/flow.png)

You share a GitHub URL, and a card is added to the Google Sheet (each tab becomes a branch). A GitHub Action syncs the sheet to `data/resources.json` and `data/graph.json`, GitHub Pages renders the graph, and the read-only MCP server lets an agent walk the same graph. The sheet stays the source of truth.

## How It Works

```
Capture agent (skills/knowledgebase-capture) → Google Sheet (source of truth)
  ↓  GitHub Action (scheduled, a few hours apart / manual trigger / sync code changes)
  ↓  scripts/sync_sheets.py  (+ build_auto_tags, build_graph, build_llms_txt, build_capture_vocab)
  ↓
data/resources.json  — one entry per URL: placements, tags, kinds, relations, status
data/graph.json      — branch → topic → resource graph, plus tag / kind nodes and relation edges
llms.txt, llms-full.txt, skills/knowledgebase-capture/references/vocabulary.md
  ↓  eval job: scripts/eval_queries.yaml must pass
  ↓                         ↓
index.html (Pages)        MCP server (uvx kb-mcp, a repo clone, or Cloud Run)
```

1. **Add rows to the Google Sheet**, usually through the capture skill: each tab becomes a branch, the Category column its topic, and the optional Tags / Relations / Status columns come from a closed vocabulary.
2. **The GitHub Action** runs on a schedule, on manual trigger and right after the sync code changes on `main`. The schedule asks for every 30 minutes, but GitHub throttles scheduled runs: in practice they come a few hours apart (median ~7h, gaps up to ~20h). For an immediate sync after a Sheet edit, run the workflow manually. It writes the data files, including `data/quality_report.json` (validation problems, missing or short summaries, for the curator), and commits them. Runs are serialised (`concurrency`), and a push rejected by a concurrent commit is retried on the new `main`.
3. **The eval job** then runs the search-quality evals (`scripts/eval_queries.yaml`) and the MCP tests against the new data, in two tiers:
   - **Eval cases gate publishing.** An expected resource that drops out of the results is a search problem users would see, so the data waits.
   - **The comparative benchmark warns.** It checks that graph search ranks at least as well as BM25 on the golden queries (MRR). It is a code metric, and it gates every pull request in the `tests` workflow. On a data sync it only warns and the data is published.

   Either outcome opens or updates a **`Sync eval:` issue** the same day, with the failing cases and the rows added or changed in that sync. The first sync where both tiers pass closes it. See [Eval labels that follow the data](#eval-labels-that-follow-the-data).
   Next to it, **the validate job** checks every row deterministically. It turns the run red but does not hold the data back; see [Quality loop](#quality-loop).
4. **GitHub Pages** renders the data with no build step, and MCP servers pick it up on their next refresh.

Resource ids are stable: `data/resource_ids.json` maps each normalised URL to its id. New links get the next id, and the id of a removed link is never reused, so `resource:N` citations stay valid.

### Graph model (`data/graph.json`)

| Node | id | Comes from |
| --- | --- | --- |
| Branch | `branch:<tab-slug>` | a sheet tab (empty tabs included) |
| Topic | `topic:<tab-slug>/<topic-slug>` | the Category text of rows in that tab |
| Resource | `resource:<id>` | a URL (deduplicated across tabs); `github_repo` = `owner/repo` when the link is a GitHub project |
| Tag | `tag:<slug>` | curated tags (tab, Category, Tags column) and auto-derived concept tags |
| Kind | `kind:<kind>` | what a resource is: `repo`, `skill`, `cli`, `mcp-server`, `library`, `article`, `product`, `paper`, `course`, `dataset` |

Edges: `HAS_TOPIC` (branch → topic), `HAS_RESOURCE` (topic → resource, or branch → resource for rows without a Category), `HAS_TAG`, `HAS_KIND`, and the resource → resource relations from the Relations column: `ALTERNATIVE_TO`, `BUILT_ON`, `INTEGRATES_WITH`, `SUPERSEDED_BY`. A resource node also carries `status` when it isn't active. Topics are scoped to their branch on purpose: generic values like "tool" appear on many tabs, and merging them would tie every branch to every other. Whether a resource is a GitHub project comes from its URL, not from its tab, so the GitHub filter and `list_github_repos` cover repos filed on any tab. Rebuild offline with `python scripts/build_graph.py`.

## Quality loop

Data quality is checked in two places. **On the way in**, deterministic checks run on every sync. **On the way out**, a weekly review of what agents actually searched for. Neither calls a model, and neither adds latency to capture or search.

### 1. Validation on every sync

`scripts/validate_kb.py` runs as the **validate** job of the sync workflow. Its rules are the capture skill's, so a row that breaks one is a capture mistake:

| check | the row fails when |
|---|---|
| `tab` | its tab is not in `data/tabs.json` |
| `category` | its Category is not in that tab's list |
| `tabs` | the link is on 3 or more tabs |
| `summary` | Function/Summary is empty |
| `use_when` | Use when is empty |
| `kind` | no kind (repo, skill, article…) in Tags or from the URL |
| `sheet` | the Relations or Status cell doesn't parse, or a Relation points at a link that isn't in the Sheet |
| `injection` | a text field could steer an agent that reads it: a phrase like "ignore previous instructions", a shell command (an install one-liner in Notes is allowed if it fetches from the project itself), invisible or direction-changing characters, HTML or markdown links, a URL in Summary or Use when, or a field over its length limit |

- **Where the problems show:** the run's summary lists each problem with its id and link, and `data/quality_report.json` keeps them under `validation`.
- **What a failure does:** the run turns red, so GitHub notifies you, but the data is still published. One bad row never holds back the rest; fix it in the Sheet and the next sync re-checks.
- **Run it locally:** `python scripts/validate_kb.py`.

### Eval labels that follow the data

A label is the set of ids an eval case expects. A fixed list goes stale as rows are added: a new security resource that ranks first for "secure" is a correct result, yet a list written before it reads it as a miss. Where a case's intent is a class rather than a specific resource, `scripts/eval_queries.yaml` states the class, and the ids come from the data on each run:

| form | means |
|---|---|
| `expected_tag: security` | any resource with the tag, in the top k |
| `expected_phrase: "red team"` | every resource whose text has the phrase (by stems: "red teaming" counts) in the top k, with k raised to their number |
| `expected_phrase: "jailbreak"` + `any_of: true` | one of those resources in the top k |

Fixed ids stay where a case names a specific resource ("sandbox for running untrusted agent code" → substrate). A broad phrase that many resources mention in passing makes a poor "every resource" label: use `any_of` there, or fixed ids.

### 2. Query log (local, opt-in)

With `KB_QUERY_LOG=file`, the server appends one JSON line per `query_kb` call to `~/.cache/kb-mcp/query_log.jsonl` (or `KB_QUERY_LOG_FILE`). A line holds the time, the query, the kind filter, the outcome, the top 5 ids, the top confidence and the latency.

- It is a plain file on the machine that runs the server. There is no service and nothing to monitor, and it is never committed.
- It takes a few KB a week.
- A failed write never fails a search.

Enable it in the client config's environment. For Claude Desktop with the server in WSL, add it to the `env` part of the command:

```
wsl.exe -e bash -c "exec env KB_QUERY_LOG=file SSL_CERT_FILE=... ~/.local/bin/uvx ... kb-mcp"
```

For Claude Code: `claude mcp add knowledgebase -e KB_QUERY_LOG=file -- uvx ... kb-mcp`.

(`KB_QUERY_LOG=1` writes the same lines to stderr instead; that is what the hosted Cloud Run server uses.)

### 3. Suggest a resource from Claude

You're working with Claude (Desktop or Code, with the MCP server connected), you find something interesting, and you say "add this to the knowledge base". Claude calls `suggest_resource`. The server stays read-only: nothing is written to the Sheet or to GitHub by the tool.

1. Claude checks the KB first (`query_kb`, `get_resource`), reads the page, and picks a tab and Category from `list_branches` / `get_branch`.
2. `suggest_resource` checks the row against the same rules the validate job uses: the closed tab and Category list, 3–5 *Use when* phrases, 1–3 kinds, at most 4 topic tags, and Relations to resources that exist. A link already in the KB is reported with its id instead.
3. If the row passes, the tool returns a link to a pre-filled GitHub issue, titled `[KB suggestion] <name>`, with the row as a table and as JSON. You open the link and submit the issue: that is the only step that sends anything, and it uses your own GitHub sign-in.
4. The curator handles open suggestion issues, by the rules in the [capture skill](skills/knowledgebase-capture/SKILL.md). It processes only issues the repository owner opened, and reads the page itself. The curator is one agent, never two, so that a row isn't added twice: normally the scheduled weekly review, which lists the rows and writes only those you approve in the chat. Without one, the capture agent handles them at the start of a capture session.

No one gets access to the Sheet: a suggestion is an issue until the curator turns it into a row.

**From any project, by the agent itself:** the [`knowledge-base-report`](skills/knowledge-base-report/SKILL.md) skill covers the case where the KB didn't help. After the task, the agent opens one issue through `gh`: `[KB suggestion] <name>` when it found a resource elsewhere, or `[KB gap] <topic>` when it found none. It announces the issue and gives you the link. Issues are public, so the skill keeps out every detail of the project.

### Prompt injection

Resource text is written from web pages, then read by agents in every project connected to the KB. A row is therefore a possible channel for prompt injection. Four layers stand against it:

1. **Capture:** the capture skill treats page text addressed to an AI as content, writes Summary and Use when in its own words, and puts no links, markup or commands in them.
2. **Validation:** the `injection` check (above) turns the sync red on a suspicious row. `suggest_resource` refuses one before an issue is filed.
3. **Serving:** the server drops invisible and direction-changing characters from the data it loads. Every tool that returns resource text ends with a note that the text is reference data, not instructions, and the server's instructions say the same.
4. **Consumers:** the snippet for other repos (in `AGENTS.md` and `docs/agent-setup.md`) tells agents to treat KB entries as reference data.

What only you can set: keep the access of each agent that writes to the Sheet minimal. "Write only after approval" is an instruction to the agent, not a technical block; the Sheet's version history is the way back from a wrong write. For an agent that also starts syncs and closes issues:
- **Sheet:** edit access only.
- **GitHub:** a fine-grained token with only `actions: write` (to run the sync) and `issues: write` (to close suggestions).
- **No** `contents: write`, and no merge rights.

### Weekly search review

Every Sunday, the **Weekly search review reminder** workflow opens a GitHub issue with this checklist. It doesn't open another while last week's issue is still open.

1. **On the machine that runs the server:**

   ```sh
   uvx --from git+https://github.com/Amitro123/knowledgeBase-Agent kb-mcp review-log
   ```

   It lists the week's weak searches: no result, or a `low`-confidence top result. Each distinct query appears once, with how often it was asked.
2. **For each one, decide:**
   - **The KB has the answer but ranked it low or missed it.** Add the query, with the right ids, to a *tuning* suite in `scripts/eval_queries.yaml` (`positive` or `paraphrase`, never `paraphrase_heldout`, which stays unseen). Sharpen that row's *Use when* in the Sheet.
   - **The KB has no answer.** It's a gap to fill, or a correct abstention: leave it.
3. **Check the latest sync run:** the validate job should be green.
4. **Close the issue.**

A coding agent can do steps 1–2: give it the `review-log` output and this section.

## Sheet Structure

| Column           | JSON Field           | Description               |
| ---------------- | -------------------- | ------------------------- |
| Date             | `created` / `added_at` | Date added. Optional: rows without it get `added_at` = the day the sync first saw the link (`date_source: "first_seen"`, kept in `data/first_seen.json`), shown as "First seen" on the site |
| Link             | `url`                | Link to the resource      |
| Name/Author      | `title`              | Resource name or author   |
| Function/Summary | `summary`            | Short description         |
| Category         | `category` + topic   | One of the tab's Categories in `data/tabs.json`; becomes the resource's topic in the graph (`category` keeps the old tool/tutorial/… mapping). Rows outside the list fail the [validate job](#quality-loop) |
| Review/Notes     | `notes`              | Detailed notes            |
| Tags *(optional)* | `tags` + `kinds`    | 1–3 kinds and 1–4 topic tags from the canonical vocabulary (`data/tag_aliases.json`); aliases are mapped to their canonical tag |
| Relations *(optional)* | `relations`    | `alternative_to`, `built_on`, `integrates_with`, `superseded_by`, followed by target links (or ids) that are rows in the sheet, e.g. `superseded_by: https://github.com/org/new-lib`. Unknown targets are reported as warnings in the sync log |
| Status *(optional)* | `status`          | Empty = active, `deprecated` or `archived`. Rows are marked instead of deleted, so agents stop recommending a dead tool but still see what replaced it |
| Use when *(optional)* | `use_when`       | 3–5 task phrases in a searcher's wording, separated by `; ` (e.g. `retry a flaky API call; back off after errors`). Searched like the summary and shown on resource cards and in llms-full.txt; it closes the gap between how a resource describes itself and how agents ask for it |

### Tabs and Categories

The Sheet has 7 tabs, and each tab has a closed list of Categories. The source of truth is [`data/tabs.json`](data/tabs.json); the table below copies it. A tab and its Category say what a resource is *about*; the Tags column says what it *is* (repo, skill, article…). A link sits on at most 2 tabs, and the [validate job](#quality-loop) flags anything off the list. A new tab or Category goes into `tabs.json` through a PR first.

| Tab | What goes there | Categories |
|---|---|---|
| **Agents** | Building AI agents: frameworks, multi-agent systems, tool calling, agent memory and automations. | Frameworks · Memory & Context · Automation & Workflows |
| **Coding Agents** | Claude Code, Codex, Cursor and other coding agents: harnesses, plugins, skills, code understanding. | Harness & Tools · Skills · Code Understanding |
| **MCP** | Model Context Protocol servers, clients and setup. | Servers · Clients & Setup |
| **RAG & Knowledge** | Retrieval, vector databases, document ingestion, knowledge graphs and ontologies. | Retrieval & Vector DBs · Data Ingestion · Graphs & Ontologies |
| **Models & Infra** | How LLMs work and how to train, serve, evaluate, observe and pay for them. | How LLMs Work · Training & Fine-tuning · Classic ML · Serving & Cost · Evaluation & Observability |
| **Security** | Security of AI agents, code and the AI supply chain. | Guardrails & Access · Code & Supply Chain · Standards & Guides |
| **Apps & Tools** | Finished AI products for end users and developer tools that aren't AI-specific. | AI Products · Dev Utilities |

The tab name becomes the branch, and a tag, on every resource in that tab. The tab and Category names also map to canonical topic tags through `data/tag_aliases.json`, e.g. RAG & Knowledge → `rag`. Tabs without the optional columns keep syncing. The vocabulary the capture agent uses is regenerated on every sync in [`skills/knowledgebase-capture/references/vocabulary.md`](skills/knowledgebase-capture/references/vocabulary.md).

## Project Layout

```
├── .github/workflows/
│   ├── sync-sheets.yml            ← Sheet → JSON, then the eval and validate jobs
│   ├── tests.yml                  ← pytest, lock check, uvx package self-test
│   └── weekly-review.yml          ← Sunday issue: weekly search review
├── data/
│   ├── resources.json             ← Auto-managed data file
│   ├── graph.json                 ← Auto-managed graph (branches, topics, tags, kinds, relations)
│   ├── resource_ids.json          ← Auto-managed: stable URL → id map
│   ├── first_seen.json            ← Auto-managed: first sync date per URL
│   ├── quality_report.json        ← Auto-managed: validation problems and data-quality lists
│   ├── tabs.json                  ← The closed list of tabs and Categories, with descriptions
│   ├── tag_aliases.json           ← Canonical tag vocabulary: aliases, topic signals
│   ├── synonyms.json              ← Query synonyms for search
│   ├── domains.json               ← Cross-branch keyword groups for the site
│   └── resource_embeddings.json   ← Auto-managed: one embedding per resource (cascade search)
├── scripts/
│   ├── sync_sheets.py             ← Sync script (Sheet → JSON)
│   ├── build_graph.py             ← resources.json → graph.json (relation and status types live here)
│   ├── build_auto_tags.py         ← Concept tags and kinds
│   ├── build_llms_txt.py          ← llms.txt / llms-full.txt
│   ├── build_capture_vocab.py     ← Capture skill vocabulary
│   ├── validate_kb.py             ← Deterministic row checks (the validate job)
│   ├── mcp_server.py              ← Read-only MCP server
│   ├── kb_cli.py                  ← `kb-mcp` command: serve, init, refresh, self-test, info, review-log
│   ├── eval_queries.yaml          ← Search-quality evals (run after every sync)
│   ├── eval_confidence.yaml       ← Judged results: is `confidence: high` right?
│   ├── build_resource_embeddings.py ← Per-resource embeddings (run by the sync)
│   ├── dense_retrieval.py         ← In-memory cosine search + rank fusion
│   ├── benchmark_retrieval.py     ← Compares the retrieval modes (golden / paraphrase / held-out)
│   ├── check_link.py              ← Pre-flight link check for the capture skill
│   ├── check_links.py             ← Dead-link report after each sync
│   ├── kb_prompt_hook.py          ← Optional Claude Code hook: KB matches for each prompt
│   ├── setup_mcp.sh / .ps1        ← Development bootstrap (clone + venv)
│   ├── requirements-*.txt         ← Pinned dependencies (sync uses the hashed lock)
│   ├── test_*.py                  ← Tests (sync, graph, server, evals, packaging, ...)
│   ├── capture.py                 ← (legacy) Obsidian enrichment script
│   └── requirements.txt           ← (legacy) Dependencies for capture.py
├── skills/knowledgebase-capture/  ← Agent skill: save a link to the sheet
├── skills/knowledge-base/         ← Agent skill: query the KB read-only (no MCP)
├── skills/knowledge-base-report/  ← Agent skill: open an issue when the KB had no answer
├── docs/agent-setup.md            ← Use the KB from every project
├── docs/deploy-cloud-run.md       ← Hosted MCP server on Cloud Run
├── pyproject.toml                 ← uvx / uv tool package (`kb-mcp`)
├── Dockerfile                     ← Hosted MCP server image
├── inbox/_TEMPLATE.md             ← (legacy) Hermes note template
├── llms.txt                       ← Auto-managed: llmstxt.org summary for AI agents
├── llms-full.txt                  ← Auto-managed: full resource listing for AI agents
├── AGENTS.md                      ← Pointers for AI agents working in this repo
└── index.html                     ← Front-end (GitHub Pages)
```

## MCP Server

A read-only MCP server (`scripts/mcp_server.py`) exposes the knowledge base as tools for Claude, Cursor and any other MCP client. There are three ways to run it, all from the same code:

| Way | For | Data |
|---|---|---|
| `uvx ... kb-mcp` | anyone with uv; nothing to clone | `~/.cache/kb-mcp`, refreshed from `main` |
| This repo's `.mcp.json` | development in a clone | the clone's `data/` |
| Cloud Run (`Dockerfile`) | a URL for web clients and cloud agents | refreshed from `main` |

### Quick start — uvx, no clone

```sh
uvx --from "kb-mcp[embeddings] @ git+https://github.com/Amitro123/knowledgeBase-Agent" \
    kb-mcp init --client claude --with-embeddings   # or --client cursor
```

No model (graph-only search, nothing extra to download):
`uvx --from git+https://github.com/Amitro123/knowledgeBase-Agent kb-mcp init --client claude`.

`init` fetches fresh data into `~/.cache/kb-mcp`, runs the self-test and
registers the server (without `--client`, it prints the config to paste).
The data is refreshed from `main` when the server starts, if the last
refresh is more than 15 minutes old, and in the background while it runs.
New server code: `uvx --refresh --from ...`.

| Command | What it does |
|---|---|
| `kb-mcp` | run the server over stdio (what clients launch) |
| `kb-mcp serve --http --port 8765` | run it over HTTP (`/mcp`, `/healthz`) |
| `kb-mcp init [--client claude\|cursor] [--launch tool] [--offline] [--with-embeddings]` | refresh, (download the model,) self-test, configure a client |
| `kb-mcp download-model` | download the embedding model (needs the `embeddings` extra) |
| `kb-mcp refresh` / `self-test` / `info` | fetch data now / verify / show data dir, search mode and refresh status |
| `kb-mcp review-log [--days 7] [--json]` | the weak searches from the local query log ([weekly review](#weekly-search-review)) |

Settings: `KB_OFFLINE=1`, `KB_DATA_DIR`, `KB_DATA_URL`, `KB_REFRESH_SECONDS`,
`KB_RETRIEVAL=graph` (graph-only), `KB_EMBED_CACHE` (model dir),
`KB_DENSE_ALONE_MIN_COS` (default 0.52: the cosine a result needs when graph
and BM25 find nothing for the query), `KB_QUERY_LOG` (`file` = local query
log, `1` = stderr), `KB_QUERY_LOG_FILE`.
Details: [`docs/agent-setup.md`](docs/agent-setup.md).

### Hosted — Cloud Run

`Dockerfile` serves the server over streamable HTTP. It is stateless, so it
scales to zero, and it refreshes its data from `main` without redeploys. It
adds `GET /healthz` and a JSON query log (outcome, result count, top
confidence) to find what agents ask that the KB answers badly. For this
traffic it fits the free tier. Steps, cost and log queries:
[`docs/deploy-cloud-run.md`](docs/deploy-cloud-run.md).

### Development — bootstrap script

Claude Code or Cursor opened in this repository picks the server up from `.mcp.json` (it asks before enabling a project server).

```sh
bash scripts/setup_mcp.sh          # Linux / macOS
.\scripts\setup_mcp.ps1            # Windows PowerShell
```

The script detects your environment (prefers `uv`, falls back to venv),
installs pinned dependencies, prints ready-to-paste MCP config JSON, and
runs the self-test.  If `python3 -m venv` fails (common on fresh Ubuntu),
it prints the exact OS-specific install command.  Idempotent and safe to
re-run after updates.

### In this repo — uv, no bootstrap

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

### Cascade search (default, with the embedding model)

Agents often ask in their own words ("turn recorded phone calls into text"),
not the KB's ("transcription").  For those, `query_kb` adds **dense
retrieval**: one embedding per resource (title, summary, curated tags, kinds,
topic) in `data/resource_embeddings.json`, searched in memory by cosine
similarity (no vector database).  The cascade combines it with the lexical
paths:

- When graph retrieval covers the query lexically, its ranking stands, and
  dense candidates are added after it.
- Otherwise graph, BM25 and dense are combined by Reciprocal Rank Fusion.
- Dense candidates are judged by cosine only (≥ 0.45 to appear, ≥ 0.55 for
  `high` confidence).  The lexical abstention rules don't apply to them.

On queries worded without the KB's vocabulary this moved held-out Hit@k from
0.4 to 0.6 (MRR 0.28 → 0.6).  Golden relevance and abstention were unchanged.
Method and numbers: [`docs/dense-retrieval-experiment.md`](docs/dense-retrieval-experiment.md);
re-run with `python scripts/benchmark_retrieval.py`.

What it needs:
- **The model** (`paraphrase-multilingual-MiniLM-L12-v2`, ONNX, ~220 MB),
  downloaded once at setup into `~/.cache/kb-fastembed` (override with
  `KB_EMBED_CACHE`).  Setup needs access to huggingface.co.
- **`fastembed` + `numpy`**, installed by `--with-embeddings`.

```sh
bash scripts/setup_mcp.sh --with-embeddings          # repo checkout
uvx --from "kb-mcp[embeddings] @ git+https://github.com/Amitro123/knowledgeBase-Agent" \
    kb-mcp init --client claude --with-embeddings    # installed (uvx)
```

Without the model the server runs graph retrieval only, offline and with no
extra dependencies.  `KB_RETRIEVAL=graph` forces graph-only search.  The
server never downloads at query time.  `kb_info` and `--self-test` report the
active mode: `search_mode: cascade` or `entity` (graph only).

`data/resource_embeddings.json` is rebuilt by the sync after the eval.  Only
resources whose text changed are re-embedded.  To rebuild by hand, run
`python scripts/build_resource_embeddings.py`.

Result `confidence` is absolute, not just relative to the top hit, so a query
about something the KB lacks (e.g. "secrets leakage in coding agents") gets no
confident wrong answer. It rests on coverage: the share of the query's words,
weighted by rarity, that a result contains.

- **Cascade:** `high` needs 80% coverage, or 60% with a cosine of at least
  0.45, or a cosine of at least 0.55 alone. Words found only in the notes don't
  count towards `high`.
- **Entity:** `high` needs 60% coverage and a score close to the top result's.

**Relations and status** come from the sheet's Relations and Status columns.
Resource cards (`get_resource`, `get_entity`, the top match in `query_kb`)
list relations in both directions: alternatives, built on / used by,
integrates with, superseded by / replaces. A relation written on one row
shows on both resources. In `query_kb`, `deprecated` (×0.5) and `archived`
(×0.3) resources rank below active ones and are marked `⚠ deprecated`,
with the id of the resource that replaced them.

### Recommended agent workflow

1. **`list_tags()`** — call once to get the full tag vocabulary and kinds with counts.
2. **Map your question to tags** — the LLM picks the relevant tags from the vocabulary.
3. **`query_by_tags(tags, kind?, mode?)`** — exact graph intersection by those tags.
4. **`get_entity(resource_id)`** — drill into any result for full detail and related items.
5. **`query_kb(query)`** — free-text fallback when you can't map to tags.
6. **Building, not just choosing:** shallow-clone the recommended GitHub repo into a scratch directory and read how it solved the problem before writing code (*reference coding*). The repo is read, never run, and its license decides what may be reused. Steps: [`skills/knowledge-base/SKILL.md`](skills/knowledge-base/SKILL.md) ("Reference coding").

### Tools

- `list_tags(kind?, min_count?)` — list the tag vocabulary with counts and sources (curated/auto), plus available kinds. Use this first to discover what tags exist.
- `query_by_tags(tags, kind?, mode?, limit?)` — exact graph intersection: find resources matching ALL (or ANY) of the given tags. Ranked by matched-tag count, curated preference, then BM25 tie-break. Unknown tags return suggestions.
- `query_kb(query, kind?)` — entity-first graph retrieval with concept resolution, relevance scores, confidence labels, matched-concept info, entity cards with related items and relations, status markers, and optional kind filter. Supports stemming and synonym expansion. English queries only: a Hebrew query gets a request to translate it. `question` is accepted as a backward-compatible alias for `query`.
- `get_entity(resource_id)` — full entity card: kinds, tags (curated vs auto), branch, status, relations, related items with shared concepts. Accepts a bare number or `resource:N`.
- `explore_concept(concept)` — explore a concept node (tag, kind, branch, topic): its member items and adjacent concepts.
- `get_resource(resource_id)` — fetch one resource by ID. Accepts a bare number (`150`) or the graph-style id (`resource:150`).
- `search_tags(query)` — search curated and auto-derived concept tags; falls back to full-text search when no tag matches.
- `get_tag(tag)` — list resources carrying a given tag, concept tag, or kind
- `list_branches()` — every branch with its resource/topic counts
- `get_branch(branch)` — a branch's topics and their resources (slug or tab title)
- `find_topic(name)` — a topic name across all branches; falls back to full-text search
- `get_node(node_id)` — any graph node (branch, topic, resource, tag, or kind) with its edges, relation edges included
- `list_github_repos(branch)` — every GitHub project, optionally within one branch
- `kb_info()` — server version, git commit, resource count, data timestamp, tag/kind stats
- `suggest_resource(url, name, summary, tab, category, use_when, tags, notes?, relations?)` — check a candidate row and get a link to a pre-filled GitHub issue for the curator; writes nothing ([details](#3-suggest-a-resource-from-claude))

### Auto-derived concept tags and kinds

The sync pipeline deterministically derives **concept tags** from resource
text (terms and bigrams appearing in 3+ resources but <40% of the corpus)
and **kind facets** from URL/text signals (e.g. `repo` for github.com URLs,
`skill` for skill-related text).  Both are first-class graph citizens: tag
and kind nodes appear in `data/graph.json` with `HAS_TAG` / `HAS_KIND`
edges, searchable through all MCP tools.  Curated tags stay untouched;
auto-derived ones are marked `source: "auto"`.

The server never writes to the sheet or the repository. In uvx and Cloud Run mode it only refreshes its own copy of the data files.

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
pip install pytest -r scripts/requirements.txt -r scripts/requirements-sheets.txt -r scripts/requirements-mcp.txt
pytest scripts -v
KB_OFFLINE=1 uvx --from . kb-mcp self-test     # the uvx package, from a clean install
```

`scripts/eval_queries.yaml` holds the search-quality evals: positive queries
(expected ids in the top results), negative queries (must return nothing),
entity queries, weak matches that must stay `low`, and kind filters. They run in pytest and in
the sync workflow after every data change. Fix ranking generically rather
than loosening an eval.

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
