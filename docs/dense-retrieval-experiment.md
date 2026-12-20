# Experiment: resource-level dense retrieval

Status: **experimental, off by default.** Turn on with `KB_RETRIEVAL=fusion`
(repo checkout with the embedding model in the cache).  Without the model or
`data/resource_embeddings.json`, the server falls back to graph retrieval.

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
- Strategy `cascade`, the one `KB_RETRIEVAL=fusion` runs:
  - If the top graph result covers the query lexically, graph's ranking
    stands and dense appends new candidates after it.
  - Otherwise the paths are combined with RRF.

## Method

- **Tuning data:** `golden` (the existing eval cases) and `paraphrase` (15
  queries plus 4 negatives).  Every parameter was chosen on these two sets:
  the dense threshold, the strategy and the confidence cut-offs.
- **Held-out data:** `paraphrase_heldout`, 10 English and 10 Hebrew queries
  plus 6 negatives.  It was committed on its own, before any threshold
  existed, and read once after the parameters were frozen.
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

## Results (local run, frozen parameters: cascade, threshold 0.45)

| suite | graph Hit@k | cascade Hit@k | graph MRR | cascade MRR | abstain (both) |
|---|---|---|---|---|---|
| golden (28 + 3 neg) | 1.0 | 1.0 | 0.847 | 0.847 | 1.0 |
| paraphrase, tuning (15 + 4 neg) | 0.133 | 0.333 | 0.091 | 0.294 | 1.0 |
| **held-out (20 + 6 neg)** | **0.2** | **0.5** | **0.138** | **0.45** | **1.0** |

- **Held-out by language:** English 4/10 → 6/10, Hebrew 0/10 → 4/10.
- **Dense alone is not enough:** golden Hit@k 0.46.  The value is in
  combining it with the lexical paths.
- **The current `hybrid` mode** (concept embeddings) adds nothing on any
  suite: held-out 0.2, the same as graph.  It also drops `ontology` from the
  golden set.
- **Latency:** cascade's p95 was about 2.4× graph's in this run (it runs both
  lexical paths and dense).  The dense part itself takes about 40 ms.  Most
  of the extra time is duplicated lexical work and can be reduced.

## Recommendation

1. **Promote the cascade to the default** once the CI benchmark confirms these
   numbers.  It meets the bar: held-out Hit@k is 0.2 → 0.5, golden relevance
   is unchanged, and abstention is unchanged.  Before or with that, remove
   the duplicated lexical work so latency stays close to graph's.
2. **Remove concept embeddings** (`concept_embeddings.json`,
   `build_embeddings.py`, the concept part of `_resolve_concepts`).  They
   cost a model dependency and a 1.7 MB file and showed no measurable value.
   If the cascade is promoted, the model dependency stays, for resource
   embeddings only.  If it is not, remove the embedding dependency entirely.
