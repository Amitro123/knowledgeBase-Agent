#!/usr/bin/env python3
"""
build_resource_embeddings.py — one multilingual embedding per resource.

The text embedded for a resource is what describes it, not how it was filed:
its title, summary, curated tags (not the structural ones), kinds and topic
labels.  Read by query_kb's cascade search (the dense path); the sync
rebuilds it after the eval.

    python scripts/build_resource_embeddings.py

A resource whose text did not change keeps its stored vector, so a sync that
touches one row rewrites one vector, not all of them.

Requires: fastembed (pip install -r scripts/requirements-embeddings.txt)
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RESOURCES_FILE = REPO_ROOT / "data" / "resources.json"
SYNONYMS_FILE = REPO_ROOT / "data" / "synonyms.json"
OUT_FILE = REPO_ROOT / "data" / "resource_embeddings.json"

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
EMBEDDING_DIM = 384
# 4 decimals: cosine scores are unchanged to ~1e-4, and the file stays small.
PRECISION = 4


def _structural_tags() -> set[str]:
    if not SYNONYMS_FILE.exists():
        return set()
    data = json.loads(SYNONYMS_FILE.read_text(encoding="utf-8"))
    return {t.lower() for t in data.get("structural_tags", [])}


def _clean_title(title: str) -> str:
    """'https://github.com/jd/tenacity' -> 'jd tenacity' (some titles are URLs)."""
    if title.startswith("http"):
        title = re.sub(r"^https?://(www\.)?(github\.com/)?", "", title).strip("/")
        title = re.sub(r"[/_.-]+", " ", title)
    return title.strip()


def resource_text(r: dict, structural: set[str]) -> str:
    branches = {p.get("branch", "").lower() for p in r.get("placements", []) or []}
    tags = [t for t in r.get("tags", []) or []
            if t.lower() not in structural and t.lower() not in branches]
    topics = sorted({p["topic"] for p in r.get("placements", []) or [] if p.get("topic")})
    parts = [_clean_title(r.get("title", "") or ""), r.get("summary", "") or ""]
    if r.get("use_when"):
        parts.append("Use when: " + "; ".join(r["use_when"]))
    if tags:
        parts.append("Tags: " + ", ".join(tags))
    if r.get("kinds"):
        parts.append("Kind: " + ", ".join(r["kinds"]))
    if topics:
        parts.append("Topic: " + ", ".join(topics))
    return ". ".join(p.strip().rstrip(".") for p in parts if p and p.strip()) + "."


def _sha(text: str) -> str:
    return hashlib.sha256(f"{MODEL_NAME}\n{text}".encode("utf-8")).hexdigest()[:16]


def build(resources: list[dict], previous: dict | None, embed) -> dict:
    structural = _structural_tags()
    old = {e["id"]: e for e in (previous or {}).get("resources", [])
           if (previous or {}).get("model") == MODEL_NAME}
    entries, todo = [], []
    for r in sorted(resources, key=lambda r: r["id"]):
        text = resource_text(r, structural)
        sha = _sha(text)
        prev = old.get(r["id"])
        if prev and prev.get("text_sha") == sha:
            entries.append(prev)
        else:
            entry = {"id": r["id"], "text_sha": sha, "embedding": None}
            entries.append(entry)
            todo.append((entry, text))
    if todo:
        vectors = embed([t for _, t in todo])
        for (entry, _), vec in zip(todo, vectors):
            entry["embedding"] = [round(float(x), PRECISION) for x in vec]
    return {"model": MODEL_NAME, "dim": EMBEDDING_DIM, "resources": entries,
            "rebuilt": len(todo)}


def main() -> None:
    try:
        from fastembed import TextEmbedding
    except ImportError:
        print("ERROR: fastembed not installed. Run: pip install -r "
              "scripts/requirements-embeddings.txt", file=sys.stderr)
        sys.exit(1)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from mcp_server import EMBED_CACHE_DIR

    resources = json.loads(RESOURCES_FILE.read_text(encoding="utf-8"))
    previous = json.loads(OUT_FILE.read_text(encoding="utf-8")) if OUT_FILE.exists() else None
    model = TextEmbedding(MODEL_NAME, cache_dir=EMBED_CACHE_DIR)
    data = build(resources, previous, lambda texts: list(model.embed(texts)))
    rebuilt = data.pop("rebuilt")
    OUT_FILE.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
                        encoding="utf-8")
    print(f"Resource embeddings: {len(data['resources'])} resources, {rebuilt} re-embedded "
          f"-> {OUT_FILE.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
