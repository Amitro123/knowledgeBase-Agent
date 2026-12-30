"""How far query_kb's `confidence: high` can be trusted, on judged results.

    python scripts/test_eval_confidence.py     # print the numbers per split

Needs the embedding model (the pytest-embeddings CI job).
"""

import importlib.util
import os
import re
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
CASES = HERE / "eval_confidence.yaml"
_ROW = re.compile(r"^- \*\*id=(\d+)\*\*.*confidence: (high|medium|low)", re.M)


def _load_server():
    spec = importlib.util.spec_from_file_location("mcp_server_conf", HERE / "mcp_server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def measure(kb, split: str | None = None) -> dict[str, float]:
    """Counts and shares over the judged results query_kb still returns."""
    high = {"answers": 0, "related": 0, "junk": 0}
    answers = 0
    for case in yaml.safe_load(CASES.read_text(encoding="utf-8"))["cases"]:
        if split and case["split"] != split:
            continue
        grade = {rid: g for g in high for rid in case.get(g, [])}
        out = str(kb.query_kb(case["query"], kind=case.get("kind", ""), max_results=8))
        for rid, conf in _ROW.findall(out):
            g = grade.get(int(rid))
            answers += g == "answers"
            if g and conf == "high":
                high[g] += 1
    total = sum(high.values())
    return {"high": total, "answers_share": high["answers"] / max(total, 1),
            "junk_share": high["junk"] / max(total, 1),
            "answers_marked_high": high["answers"] / max(answers, 1)}


@pytest.mark.embeddings
def test_high_confidence_is_mostly_right():
    kb = _load_server()
    if not kb._dense_available():
        reason = "cascade search not available (no embedding model)"
        if os.environ.get("KB_REQUIRE_EMBEDDINGS") == "1":
            pytest.fail(reason)
        pytest.skip(reason)
    m = measure(kb)
    assert m["high"] >= 80, m      # enough judged results left to say anything
    assert m["junk_share"] <= 0.20, m          # 0.15 when set, 0.28 before
    assert m["answers_marked_high"] >= 0.62, m  # 0.70 when set


if __name__ == "__main__":
    server = _load_server()
    for name in ("tune", "check", None):
        print(name or "all", {k: round(v, 2) for k, v in measure(server, name).items()})
