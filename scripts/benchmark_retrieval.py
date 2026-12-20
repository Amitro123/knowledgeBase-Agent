#!/usr/bin/env python3
"""Compare the retrieval modes on the golden queries in eval_queries.yaml.

    python scripts/benchmark_retrieval.py            # markdown table
    python scripts/benchmark_retrieval.py --json     # machine-readable

Modes:
  bm25    keyword search only (_search_resources)
  graph   entity-first graph retrieval, no embeddings (what query_kb runs by default)
  hybrid  graph retrieval + concept embeddings (only when the model is in the cache)

Metrics, per mode:
  Recall@5   share of expected ids found in the top 5 ("any_of" cases: 1 if any is)
  Hit@k      share of cases that pass with the case's own k (what the eval asserts)
  MRR@10     mean reciprocal rank of the first expected id in the top 10
  Abstain    share of negative queries that correctly return nothing
  p50 / p95  latency per query in ms, after one warm-up query

Suites: "golden" (the eval cases) and "paraphrase" (queries that avoid the
KB's own words, the case for hybrid), each in its own table.

The question it answers: does the extra machinery (concepts, embeddings) beat
plain BM25 on the cases we care about?  It measures, it does not gate.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

RELEVANCE_SETS = ("positive", "entity_positive", "hybrid_positive")
ABSTAIN_SETS = ("negative", "hybrid_negative")

# Each suite is reported in its own table.  "paraphrase" queries avoid the KB's
# own words: the case for (or against) hybrid retrieval.
SUITES = {
    "golden": (RELEVANCE_SETS, ABSTAIN_SETS),
    "paraphrase": (("paraphrase",), ("paraphrase_negative",)),
}


def load_cases(path: Path = HERE / "eval_queries.yaml",
               suite: str = "golden") -> tuple[list[dict], list[str]]:
    relevance_sets, abstain_sets = SUITES[suite]
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    relevance, seen = [], set()
    for name in relevance_sets:
        for case in config.get(name, []) or []:
            if case.get("expected_ids") and case["query"] not in seen:
                seen.add(case["query"])
                relevance.append({**case, "set": name})
    negatives = []
    for name in abstain_sets:
        for case in config.get(name, []) or []:
            if case["query"] not in negatives:
                negatives.append(case["query"])
    return relevance, negatives


def _retriever(m, mode: str, resources: list[dict], graph: dict):
    if mode == "bm25":
        return lambda q: [r.get("id") for _, r, _ in m._search_resources(q, resources, 10)]
    return lambda q: [r.get("id") for _, r, _, _ in m._graph_retrieve(q, resources, graph, 10)[0]]


def run_mode(m, mode: str, relevance: list[dict], negatives: list[str]) -> dict:
    m._skip_embeddings = mode != "hybrid"
    if mode == "hybrid" and m._search_mode() != "entity-hybrid":
        return {"mode": mode, "available": False}
    resources, graph = m._load_resources(), m._load_graph()
    search = _retriever(m, mode, resources, graph)
    search("warm up caches")

    times: list[float] = []

    def timed(q: str) -> list:
        t0 = time.perf_counter()
        ids = search(q)
        times.append((time.perf_counter() - t0) * 1000)
        return ids

    recall5, hits, rr, misses = [], [], [], []
    for case in relevance:
        ids = timed(case["query"])
        expected = case["expected_ids"]
        k = case.get("k", 10)
        if case.get("any_of"):
            recall5.append(1.0 if any(e in ids[:5] for e in expected) else 0.0)
            ok = any(e in ids[:k] for e in expected)
        else:
            recall5.append(sum(e in ids[:5] for e in expected) / len(expected))
            ok = all(e in ids[:k] for e in expected)
        hits.append(1.0 if ok else 0.0)
        if not ok:
            misses.append(case["query"])
        ranks = [ids.index(e) + 1 for e in expected if e in ids[:10]]
        rr.append(1.0 / min(ranks) if ranks else 0.0)

    abstained = [1.0 if not timed(q) else 0.0 for q in negatives]
    times.sort()
    return {
        "mode": mode,
        "available": True,
        "cases": len(relevance),
        "negatives": len(negatives),
        "recall@5": round(statistics.mean(recall5), 3) if recall5 else None,
        "hit@k": round(statistics.mean(hits), 3) if hits else None,
        "mrr@10": round(statistics.mean(rr), 3) if rr else None,
        "abstain": round(statistics.mean(abstained), 3) if abstained else None,
        "p50_ms": round(statistics.median(times), 1),
        "p95_ms": round(times[min(len(times) - 1, int(len(times) * 0.95))], 1),
        "misses": misses,
    }


def benchmark(modes=("bm25", "graph", "hybrid"), suite: str = "golden") -> list[dict]:
    import mcp_server as m
    relevance, negatives = load_cases(suite=suite)
    return [{"suite": suite, **run_mode(m, mode, relevance, negatives)} for mode in modes]


def to_markdown(rows: list[dict]) -> str:
    return "\n\n".join(
        _suite_table([r for r in rows if r.get("suite", "golden") == s], s)
        for s in dict.fromkeys(r.get("suite", "golden") for r in rows))


def _suite_table(rows: list[dict], suite: str) -> str:
    first = next((r for r in rows if r.get("available")), {})
    lines = [
        f"## Retrieval benchmark: {suite} ({first.get('cases', 0)} relevance cases, "
        f"{first.get('negatives', 0)} negative queries)",
        "",
        "| Mode | Recall@5 | Hit@k | MRR@10 | Abstain | p50 ms | p95 ms |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        if not r.get("available"):
            lines.append(f"| {r['mode']} | (embedding model not in cache) | | | | | |")
            continue
        lines.append(f"| {r['mode']} | {r['recall@5']} | {r['hit@k']} | {r['mrr@10']} | "
                     f"{r['abstain']} | {r['p50_ms']} | {r['p95_ms']} |")
    for r in rows:
        if r.get("misses"):
            lines.append(f"\n**{r['mode']} misses** (Hit@k): " + "; ".join(r["misses"]))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--modes", default="bm25,graph,hybrid")
    parser.add_argument("--suites", default=",".join(SUITES))
    args = parser.parse_args(argv)
    modes = tuple(args.modes.split(","))
    rows = [row for s in args.suites.split(",") for row in benchmark(modes, s)]
    print(json.dumps(rows, indent=2, ensure_ascii=False) if args.json else to_markdown(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
