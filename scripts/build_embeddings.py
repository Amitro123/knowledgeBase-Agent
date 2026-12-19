#!/usr/bin/env python3
"""
build_embeddings.py — Precompute embeddings for concept nodes in the graph.

Embeds concept labels (tags, kinds, branches, topics) — NOT individual
resources — using a small multilingual ONNX model.  Each concept's
embedding text is built from its label, synonyms in both languages,
and the titles of its top member resources.  Stored in
data/concept_embeddings.json.

Run after graph.json is built:

    python scripts/build_embeddings.py

Requires: fastembed (pip install -r scripts/requirements-embeddings.txt)
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RESOURCES_FILE = REPO_ROOT / "data" / "resources.json"
GRAPH_FILE = REPO_ROOT / "data" / "graph.json"
SYNONYMS_FILE = REPO_ROOT / "data" / "synonyms.json"
EMBEDDINGS_FILE = REPO_ROOT / "data" / "concept_embeddings.json"

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
EMBEDDING_DIM = 384


def _load_synonyms() -> dict[str, set[str]]:
    """Load synonym map for enriching concept embedding text."""
    if not SYNONYMS_FILE.exists():
        return {}
    data = json.loads(SYNONYMS_FILE.read_text(encoding="utf-8"))
    syn_map: dict[str, set[str]] = {}
    for concept, related in data.get("english", {}).items():
        group = {concept.lower()} | {r.lower() for r in related}
        for term in group:
            syn_map.setdefault(term, set()).update(group - {term})
    for heb, eng_list in data.get("hebrew", {}).items():
        for eng in eng_list:
            syn_map.setdefault(heb, set()).add(eng.lower())
            syn_map.setdefault(eng.lower(), set()).add(heb)
    return syn_map


def _concept_embedding_text(
    node: dict, member_titles: list[str], syn_map: dict[str, set[str]],
) -> str:
    """Build the text to embed for a concept node.

    Combines the concept label, its synonyms (English + Hebrew),
    and the titles of its top member resources.
    """
    label = node.get("label", "")
    parts = [label]

    for token in label.lower().split():
        # sorted: a set's order changes between processes, and a different
        # word order gives a different vector on every rebuild.
        for syn in sorted(syn_map.get(token, ())):
            parts.append(syn)

    for title in member_titles[:5]:
        parts.append(title)

    return " ".join(parts)


def main() -> None:
    if not GRAPH_FILE.exists():
        print(f"ERROR: {GRAPH_FILE} not found", file=sys.stderr)
        sys.exit(1)

    try:
        from fastembed import TextEmbedding
    except ImportError:
        print("ERROR: fastembed not installed. Run: pip install -r scripts/requirements-embeddings.txt",
              file=sys.stderr)
        sys.exit(1)

    graph = json.loads(GRAPH_FILE.read_text(encoding="utf-8"))
    resources = json.loads(RESOURCES_FILE.read_text(encoding="utf-8")) if RESOURCES_FILE.exists() else []
    res_by_id = {f"resource:{r['id']}": r for r in resources}
    syn_map = _load_synonyms()

    nodes_by_id = {n["id"]: n for n in graph.get("nodes", [])}

    res_by_concept: dict[str, list[str]] = {}
    for e in graph.get("edges", []):
        src, tgt, etype = e["source"], e["target"], e["type"]
        if etype in ("HAS_TAG", "HAS_KIND"):
            src_node = nodes_by_id.get(src)
            if src_node and src_node["type"] == "resource":
                res_by_concept.setdefault(tgt, []).append(src)
        elif etype == "HAS_RESOURCE":
            tgt_node = nodes_by_id.get(tgt)
            if tgt_node and tgt_node["type"] == "resource":
                res_by_concept.setdefault(src, []).append(tgt)

    concept_types = {"tag", "kind", "branch", "topic"}
    concept_nodes = [n for n in graph["nodes"] if n["type"] in concept_types]

    print(f"Building concept embeddings for {len(concept_nodes)} concepts ...")
    print(f"  Model: {MODEL_NAME}")

    texts = []
    cids = []
    for n in concept_nodes:
        nid = n["id"]
        member_rids = res_by_concept.get(nid, [])
        member_titles = [
            res_by_id[rid]["title"]
            for rid in member_rids[:5]
            if rid in res_by_id
        ]
        text = _concept_embedding_text(n, member_titles, syn_map)
        texts.append(text)
        cids.append(nid)

    t0 = time.time()
    model = TextEmbedding(MODEL_NAME)
    embeddings = list(model.embed(texts))
    t1 = time.time()
    print(f"  Embedded {len(embeddings)} concepts in {t1 - t0:.2f}s")

    entries = []
    for i, cid in enumerate(cids):
        entries.append({
            "id": cid,
            "embedding": [round(v, 6) for v in embeddings[i].tolist()],
        })

    manifest = {
        "model": MODEL_NAME,
        "dim": EMBEDDING_DIM,
        "count": len(entries),
        "concepts": entries,
    }

    EMBEDDINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    EMBEDDINGS_FILE.write_text(
        json.dumps(manifest, ensure_ascii=False),
        encoding="utf-8",
    )
    size_kb = EMBEDDINGS_FILE.stat().st_size / 1024
    print(f"Wrote {EMBEDDINGS_FILE} ({size_kb:.0f} KB, {manifest['count']} entries)")


if __name__ == "__main__":
    main()
