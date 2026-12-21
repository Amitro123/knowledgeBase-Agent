# Deploy the MCP server to Cloud Run

One hosted server that every agent connects to by URL: no clone, no venv,
and the data is never stale.

```
Google Sheet ──sync (hours)──▶ main: data/*.json ──refresh (15 min)──▶ Cloud Run ──/mcp──▶ agents
```

- **Transport:** MCP streamable HTTP at `/mcp`, stateless, JSON responses,
  so any instance answers any request and the service can scale to zero.
- **Data:** the image ships a snapshot of `data/` for an instant start. On
  startup and then every `KB_REFRESH_SECONDS`, the server fetches
  `resources.json`, `graph.json`, `tag_aliases.json` and `synonyms.json` from
  `KB_DATA_URL` (raw GitHub, `main`). It validates all of them, then swaps
  them in together and rebuilds its caches. A failed or invalid fetch keeps
  the last good data. It also fetches `resource_embeddings.json` when it can;
  if that fails, the old copy stays. **Data changes need no redeploy**; only
  code changes do.
- **Search:** cascade (graph + BM25 + dense retrieval over per-resource
  embeddings).  The embedding model (~220 MB) is baked into the image at
  build time, and the server never downloads it at runtime.  The build
  fails if Hugging Face can't be reached, rather than ship a graph-only
  server.  The image is about 1 GB.
- **Health:** `GET /healthz` returns the resource count, graph timestamp and
  last refresh status (503 if no data).
- **Query log:** one JSON line per `query_kb` call (query text, outcome,
  result count, top confidence, top id, latency). It holds no client identity.
  Cloud Logging stores it as structured logs.
- **No auth:** the data is already public on GitHub. Cost and abuse are
  capped by `--max-instances` and `--concurrency`.

## Cost

With `--min-instances 0` this fits Cloud Run's always-free tier for a
personal or team KB. The free tier covers millions of requests a month, and
logs are free up to a monthly allowance. You still need a billing account
(a card) to enable Cloud Run. Set a budget alert (step 5) so a surprise
can't go unnoticed. The trade-off of scaling to zero is a cold start of a
few seconds on the first request after idle.  With cascade search the first
query on a new instance also loads the model (about a second more).

Memory: the server peaks at about 700 MB once the model is loaded, so it
needs `--memory 1Gi`.  That uses the free tier's GiB-seconds twice as fast as
512Mi.  For a personal or team KB that scales to zero it still fits the free
tier.

Image builds (Cloud Build) and image storage (Artifact Registry) also have
free quotas that cover occasional deploys. Keep only the latest images (step 4).

## 1. One-time setup

```bash
gcloud auth login
gcloud projects create kb-mcp-<suffix>          # or use an existing project
gcloud config set project kb-mcp-<suffix>
# Link a billing account (console: Billing → Link a billing account), then:
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com
```

## 2. Deploy

From the repo root (the `Dockerfile` there is used automatically):

```bash
gcloud run deploy kb-mcp \
  --source . \
  --region us-central1 \
  --allow-unauthenticated \
  --min-instances 0 --max-instances 2 \
  --concurrency 40 --cpu 1 --memory 1Gi \
  --set-env-vars KB_COMMIT=$(git rev-parse --short HEAD)
```

`us-central1` is a free-tier region. The command prints the service URL,
for example `https://kb-mcp-xxxxx-uc.a.run.app`.

Redeploy with the same command after a code change to `scripts/`.

## 3. Verify

```bash
URL=https://kb-mcp-xxxxx-uc.a.run.app
curl -s $URL/healthz                     # {"status":"ok","resources":...,"search_mode":"cascade",...}
python scripts/mcp_server.py --self-test # local sanity check of the same code
```

Connect an agent:

```bash
claude mcp add --transport http knowledgebase $URL/mcp     # Claude Code
```

Cursor (`~/.cursor/mcp.json`) and other clients that take a URL:

```json
{ "mcpServers": { "knowledgebase": { "url": "https://kb-mcp-xxxxx-uc.a.run.app/mcp" } } }
```

## 4. Keep image storage small

```bash
gcloud artifacts repositories list --location us-central1
# Console → Artifact Registry → cloud-run-source-deploy → Cleanup policies:
# "Keep most recent versions: 3".
```

## 5. Budget alert

Console → Billing → Budgets & alerts → Create budget. Set the amount to $1
and alert at 50% / 100%.

## 6. Read the query log

Logs Explorer, resource *Cloud Run Revision* / service `kb-mcp`:

```
jsonPayload.event="query_kb" AND (jsonPayload.outcome="no_match" OR jsonPayload.top_confidence="low")
```

These are the queries agents asked that the KB couldn't answer well: add
resources for them, or add them to `scripts/eval_queries.yaml` if ranking
missed something the KB has. Refresh problems show up as
`jsonPayload.event="data_refresh_error"`.

## Settings

| Env var | Default (Dockerfile) | Meaning |
|---------|---------------------|---------|
| `KB_DATA_URL` | raw GitHub `main/data` | Where to refresh data from; unset = no refresh |
| `KB_REFRESH_SECONDS` | `900` | Refresh interval (min 60) |
| `KB_QUERY_LOG` | `1` | `1` = JSON query log on stderr; `file` = append to a local JSONL file (see the README's Quality loop) |
| `KB_COMMIT` | – | Shown as `git_commit` in `kb_info` and `/healthz` |
| `KB_EMBED_CACHE` | `/app/.kb-fastembed` | Where the baked-in model lives |
| `KB_RETRIEVAL` | – | `graph` = graph-only search (model unused) |
| `PORT` | set by Cloud Run | Listen port (`MCP_PORT` overrides) |

With request-based billing, Cloud Run gives an instance CPU only while it
serves a request. The background refresh can therefore run late on an idle
instance. Every new instance refreshes before it serves, and idle instances
are recycled, so the data lags `main` by at most about the refresh interval
plus the instance's idle lifetime.
