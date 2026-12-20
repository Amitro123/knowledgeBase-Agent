# Resource-level dense retrieval (cascade search)

Status: **adopted, query_kb's default** whenever the embedding model is
installed (`search_mode: cascade`).  Without the model or
`data/resource_embeddings.json`, or with `KB_RETRIEVAL=graph`, the server runs
graph retrieval only (`search_mode: entity`).  The concept-embedding "hybrid"
mode it replaced has been removed.  This page records how the change was
evaluated.

## What it is

- `scripts/build_resource_embeddings.py`: one embedding per resource
  (`paraphrase-multilingual-MiniLM-L12-v2`, 384 dims) built from the title,
  summary, curated tags, kinds and topic.  Structural tags and branch slugs
  are left out.  Unchanged resources keep their vector, so a sync re-embeds
  only the rows that changed.  The file is about 0.6 MB.
- `scripts/dense_retrieval.py`: cosine search over an in-memory matrix (no
  vector database) and Reciprocal Rank Fusion.
- `_fused_retrieve` in `mcp_server.py` is the fusion of the retrieval paths:
  - Dense candidates are judged by cosine only.  The lexical coverage penalty
    and the "query term the KB lacks" abstention apply to the lexical paths
    only.
  - Confidence for a dense candidate comes from its cosine (≥ 0.55 high,
    ≥ 0.45 medium).  The label shown is the better of the lexical and the
    semantic one.
- Strategy `cascade`, what query_kb runs:
  - If the top graph result covers the query lexically, graph's ranking
    stands and dense appends new candidates after it.
  - Otherwise the paths are combined with RRF.

## Method

- **Tuning data:** `golden` (the existing eval cases) and `paraphrase` (15
  queries plus 4 negatives).  Every parameter was chosen on these two sets:
  the dense threshold, the strategy and the confidence cut-offs.
- **Held-out data:** `paraphrase_heldout`, written as 10 English and 10
  Hebrew queries plus 6 negatives.  It was committed on its own, before any
  threshold existed, and read once after the parameters were frozen.  The
  Hebrew cases were later removed from every eval set on request, since the
  KB serves agents, which query in English.  The current suite is 10 English
  queries and 3 negatives.
- **Reproduce:** `python scripts/benchmark_retrieval.py` (all modes and
  suites), or `--sweep 0.3,0.35,0.4,0.45,0.5` for the tuning sweep.

Tuning findings:
- **Plain RRF** (and RRF with graph weighted ×2) lost golden-set rank, with
  Hit@k dropping from 1.0 to 0.93–0.96.  On queries graph already answers,
  dense candidates displaced correct results.
- **The cascade** kept graph's golden results exactly and had the same
  paraphrase gain.
- **Gibberish** (`xyzzy frobnicator qwplm`) gets cosine 0.447, higher than
  some correct paraphrase answers (0.38–0.39), so no threshold separates them.
  - At a threshold of 0.45, abstention stays at 1.0 and the paraphrase gain
    is smaller.
  - At 0.35, the gain doubles but gibberish returns results.
  - The default is 0.45, the only point with no regression.

## Results at adoption (CI, frozen parameters: cascade, threshold 0.45)

| suite | graph Hit@k | cascade Hit@k | graph MRR | cascade MRR | abstain (both) |
|---|---|---|---|---|---|
| golden (28 + 3 neg) | 1.0 | 1.0 | 0.847 | 0.847 | 1.0 |
| paraphrase, tuning (15 + 4 neg) | 0.133 | 0.333 | 0.091 | 0.294 | 1.0 |
| **held-out (20 + 6 neg)** | **0.2** | **0.5** | **0.138** | **0.45** | **1.0** |

- **Held-out by language:** English 4/10 → 6/10, Hebrew 0/10 → 4/10.
- **After the Hebrew cases were removed** (English only, local run):
  - Golden: Hit@k 1.0 → 1.0, MRR 0.864 → 0.864.
  - Held-out: Hit@k 0.4 → 0.6, MRR 0.275 → 0.6.
  - Abstention 1.0 everywhere.
- **Dense alone is not enough:** golden Hit@k 0.46.  The value is in
  combining it with the lexical paths.
- **The current `hybrid` mode** (concept embeddings) adds nothing on any
  suite: held-out 0.2, the same as graph.  It also drops `ontology` from the
  golden set.
- **Latency:** cascade's p95 was about 1.7× graph's in CI at first.  The
  dense part takes 4–40 ms; the rest was duplicated lexical work.  A
  per-query memo now computes BM25 and the term weights once per query, and
  cascade latency is at graph's level.

## Decision

1. **The cascade is the default.**  It met the bar: a held-out paraphrase gain
   with no regression in golden relevance or abstention.  The duplicated
   lexical work was removed with it.
2. **Concept embeddings were removed** (`concept_embeddings.json`,
   `build_embeddings.py`, the embedding branch of `_resolve_concepts`).  They
   showed no measurable value on any suite.  The model dependency stays, for
   resource embeddings only, and is optional: without it, search is
   graph-only.

## Follow-up: out-of-scope requests (after Use when)

A test run through Claude Desktop questions showed what the short negatives
never did: out-of-scope requests phrased like real ones ("an AI tool that
designs knitting patterns") reach cosine 0.45–0.52 on generic collection
resources, while graph and BM25 find nothing.  Cascade then answered them
with "medium" confidence.

- Eight such requests were added to `paraphrase_negative` (tuning).  Cascade
  abstained on 9 of 12 paraphrase negatives.
- No cosine separates them from the true dense-only hits (0.453, 0.456, 0.6
  on the paraphrase suite); a hubness correction did not either.
- `DENSE_ALONE_MIN_COS = 0.52` now applies only when graph and BM25 return
  nothing.  On the tuning suites: paraphrase abstain 0.75 → 1.0, paraphrase
  Hit@k 0.8 → 0.667 (two dense-only hits lost), golden unchanged.  A wrong
  answer with "medium" confidence costs an agent more than a miss it can
  rephrase.
- Checked once afterwards: held-out Hit@k 0.9 and abstain 1.0 (unchanged);
  the Desktop question set abstained on 4 of 5 (was 1 of 5) and found 22 of
  23 in the top 3.

