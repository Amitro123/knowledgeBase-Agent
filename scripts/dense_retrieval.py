"""Dense retrieval over per-resource embeddings, and rank fusion.

Part of query_kb's default cascade search; mcp_server imports this only when
the embedding model is in the local cache (otherwise search is graph-only).
No vector database: ~200 vectors of 384 floats are one matrix product per
query.

Dense candidates are judged by cosine similarity alone.  The lexical rules
(term-coverage penalty, abstaining on query terms the KB lacks) belong to the
lexical paths and are not applied here: a paraphrase shares no words with its
answer by definition.
"""

from __future__ import annotations

import json
from pathlib import Path


class DenseIndex:
    def __init__(self, ids: list[int], matrix, model: str):
        self.ids = ids
        self.matrix = matrix  # rows L2-normalised
        self.model = model

    def search(self, query_vec, k: int, min_cos: float) -> list[tuple[int, float]]:
        import numpy as np
        q = np.asarray(query_vec, dtype=np.float32)
        norm = float(np.linalg.norm(q))
        if norm == 0:
            return []
        sims = self.matrix @ (q / norm)
        order = np.argsort(-sims)[:k]
        return [(self.ids[i], float(sims[i])) for i in order if sims[i] >= min_cos]


def load_index(path: Path, model_name: str) -> DenseIndex | None:
    """None if the file is missing, unreadable or built with another model."""
    try:
        import numpy as np
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ImportError, OSError, ValueError):
        return None
    if data.get("model") != model_name:
        return None
    rows = [e for e in data.get("resources", []) if e.get("embedding")]
    if not rows:
        return None
    m = np.asarray([e["embedding"] for e in rows], dtype=np.float32)
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return DenseIndex([e["id"] for e in rows], m / norms, model_name)


def rrf(rankings: list[list[int]], k: int = 60,
        weights: list[float] | None = None) -> list[tuple[int, float]]:
    """Reciprocal Rank Fusion: score(d) = sum over rankings of w / (k + rank)."""
    scores: dict[int, float] = {}
    for i, ranking in enumerate(rankings):
        w = weights[i] if weights else 1.0
        for rank, rid in enumerate(ranking, start=1):
            scores[rid] = scores.get(rid, 0.0) + w / (k + rank)
    return sorted(scores.items(), key=lambda t: (-t[1], t[0]))
