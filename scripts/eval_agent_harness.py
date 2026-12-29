#!/usr/bin/env python3
"""Shared evaluation harness: production-path + component-level, all suites.

Layers:
  production  query_kb (direct IDs only, excludes related-resource mentions)
  bm25/graph/dense/cascade  raw component retrieval

Suites: golden, paraphrase, paraphrase-heldout, agent, agent-heldout.
Requires frozen a710de0 corpus + embedding model.  Fails hard on mismatch.

Usage: python scripts/eval_agent_harness.py [--json] [--mode MODE]
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import mcp_server as kb
try:
    import yaml
except ImportError:
    sys.exit("pyyaml required")

CHECKSUMS = {
    "resources.json": "b30260f6dde068b1376b5129cc17fdce68c7713cac84558e5a0fcbe87240b9db",
    "graph.json": "9785498ca962bdec5be80cf2386d62ad9e6789ed4f71b6d0556e20c371cc75f8",
    "resource_embeddings.json": "34e8dfbb9765e1304ee2efd9c5ea712463894dc2b84b59536d58aba068d9a2db",
}
DIRECT_RE = re.compile(r"^- \*\*id=(\d+)\*\*", re.MULTILINE)

def _verify():
    for name, exp in CHECKSUMS.items():
        p = kb.DATA_DIR / name
        if not p.exists(): sys.exit(f"FATAL: {name} missing")
        if hashlib.sha256(p.read_bytes()).hexdigest() != exp:
            sys.exit(f"FATAL: {name} checksum mismatch")
    if not kb._dense_available():
        sys.exit("FATAL: embeddings unavailable")

# ── Agent suite (original contracts) ─────────────────────────────────────────
A_POS = [
    {"label":"Q1","q":"testing verification debugging code review security","kind":"skill","exp":[150,162,157],"k":8,"any_of":True},
    {"label":"code-quality","q":"code quality linting static analysis best practices","kind":"","exp":[137],"k":8,"any_of":True},
    {"label":"orchestration","q":"agent orchestration workflow automation scheduling","kind":"","exp":[],"k":8,"min_results":2},
]
A_NORES = [
    {"label":"Q2","q":"docker ci github actions testing vitest python unittest"},
    {"label":"Q3","q":"observability telemetry cost attribution finops openrouter kql"},
]
A_NEG = [
    {"label":"kubernetes","q":"kubernetes helm chart deployment yaml manifests pod scaling"},
    {"label":"sourdough","q":"sourdough bread baking fermentation flour yeast oven temperature"},
    {"label":"css","q":"css grid flexbox responsive design tailwind bootstrap styling"},
    {"label":"wine","q":"Which AI app can help me pick a good wine for dinner?"},
    {"label":"flights","q":"Is there an agent that books cheap flights and hotels for my vacation?"},
    {"label":"renovation","q":"home renovation plumbing electrical wiring building permits"},
]
H_POS = [
    {"label":"security-scan","q":"security scanning vulnerability assessment pentesting code audit","exp":[150,157,162],"k":8,"any_of":True},
    {"label":"llm-eval","q":"LLM evaluation metrics benchmarking accuracy testing quality","exp":[41,22],"k":8,"any_of":True},
    {"label":"agent-memory","q":"agent memory persistence context window management long-term","exp":[186,182,99],"k":8,"any_of":True},
    {"label":"kg","q":"knowledge graph ontology entity extraction relationship mapping","exp":[99,131,132,133,140],"k":8,"any_of":True},
]
H_NEG = [
    {"label":"terraform","q":"terraform ansible puppet chef infrastructure provisioning cloud"},
    {"label":"accounting","q":"accounting invoicing payroll tax compliance financial reporting"},
    {"label":"game-dev","q":"game development unity unreal engine physics rendering 3d"},
]

# ── Retrieval helpers ────────────────────────────────────────────────────────
def _has_param(fn, name):
    return name in fn.__code__.co_varnames

def _comp_bm25(q, res, g, k, kind="", corpus=None):
    kw = {"corpus": corpus} if corpus and _has_param(kb._search_resources, "corpus") else {}
    return [r.get("id") for _,r,_ in kb._search_resources(q, res, k, **kw)]

def _comp_graph(q, res, g, k, kind="", corpus=None):
    kb._skip_embeddings = True
    try:
        kw = {"corpus": corpus} if corpus and _has_param(kb._graph_retrieve, "corpus") else {}
        r,_,_ = kb._graph_retrieve(q, res, g, k, kind, **kw)
    finally: kb._skip_embeddings = False
    return [x.get("id") for _,x,_,_ in r]

def _comp_dense(q, res, g, k, kind="", corpus=None):
    return [r[1].get("id") for r in kb._dense_retrieve(q, res, k)]

def _comp_cascade(q, res, g, k, kind="", corpus=None):
    kw = {"corpus": corpus} if corpus and _has_param(kb._fused_retrieve, "corpus") else {}
    return [it["id"] for it in kb._fused_retrieve(q, res, g, k, kind, strategy="cascade", **kw)]

COMPS = {"bm25":_comp_bm25, "graph":_comp_graph, "dense":_comp_dense, "cascade":_comp_cascade}

def _prod(q, k=10, kind=""):
    out = kb.query_kb(query=q, max_results=k, kind=kind)
    ids = [int(m.group(1)) for m in DIRECT_RE.finditer(out)]
    hi = "confidence: high" in out
    return ids, out, hi

# ── Metrics ──────────────────────────────────────────────────────────────────
def mrr(ids, exp, k=10):
    for i,r in enumerate(ids[:k],1):
        if r in exp: return 1.0/i
    return 0.0
def hit(ids, exp, k): return 1 if set(ids[:k])&set(exp) else 0
def recall(ids, exp, k): return len(set(ids[:k])&set(exp))/len(exp) if exp else 1.0

# ── Golden suite loader ──────────────────────────────────────────────────────
def _golden():
    from benchmark_retrieval import expand_tag_cases
    p = Path(__file__).resolve().parent / "eval_queries.yaml"
    c = yaml.safe_load(p.read_text(encoding="utf-8"))
    return expand_tag_cases(c, kb._load_resources())

# ── Evaluate ─────────────────────────────────────────────────────────────────
def _run_pos(cases, fn, resources, graph, is_prod=False):
    out = []
    for c in cases:
        q = c.get("q", c.get("query","")); kind = c.get("kind","")
        k = max(c.get("k",10), 10); exp = c.get("exp", c.get("expected_ids",[]))
        any_of = c.get("any_of",False); min_res = c.get("min_results",0)
        rset = resources; corpus = None
        if kind:
            rset = [r for r in resources if kind in r.get("kinds",[])]
            corpus = resources
        if is_prod:
            ids, raw, hi = _prod(q, k, kind)
        else:
            ids = fn(q, rset, graph, k, kind, corpus=corpus); hi = False
        found = sorted(set(exp)&set(ids[:k]))
        ok = (bool(found) if any_of else not(set(exp)-set(ids[:k]))) if exp else True
        if min_res: ok = ok and len(ids) >= min_res
        out.append({"label":c.get("label",""),"ids":ids[:k],"n":len(ids),"found":found,
            "pass":ok,"hit":hit(ids,exp,k),"mrr":round(mrr(ids,exp,10),3),
            "r5":round(recall(ids,exp,5),2),"hi":hi})
    return out

def _run_neg(cases, fn, resources, graph, is_prod=False):
    out = []
    for c in cases:
        q = c.get("q", c.get("query","")); label = c.get("label","")
        if is_prod:
            ids, raw, hi = _prod(q, 10)
        else:
            ids = fn(q, resources, graph, 10); hi = False
        out.append({"label":label,"n":len(ids),"ids":ids[:5],"pass":len(ids)==0,"hi":hi})
    return out

def evaluate(modes=None):
    _verify()
    res = kb._load_resources(); g = kb._load_graph()
    golden = _golden()
    modes = modes or list(COMPS.keys())
    gp = [c for s in ("positive","entity_positive","cascade_positive") for c in golden.get(s,[])]
    gn = [c for s in ("negative","cascade_negative") for c in golden.get(s,[])]
    pp = golden.get("paraphrase",[]); pn = golden.get("paraphrase_negative",[])
    hp = golden.get("paraphrase_heldout",[]); hn = golden.get("paraphrase_heldout_negative",[])
    # Normalize negative cases to have label
    for lst in (gn, pn, hn):
        for c in lst:
            if "label" not in c: c["label"] = c.get("comment","")[:30]

    all_r = {}
    # Production path
    pm = kb._search_mode()
    pd = {}
    pd["gp"]=_run_pos(gp,None,res,g,True); pd["gn"]=_run_neg(gn,None,res,g,True)
    pd["ap"]=_run_pos(A_POS,None,res,g,True); pd["anr"]=_run_neg(A_NORES,None,res,g,True)
    pd["an"]=_run_neg(A_NEG,None,res,g,True)
    pd["hp"]=_run_pos(H_POS,None,res,g,True); pd["hn"]=_run_neg(H_NEG,None,res,g,True)
    pd["pp"]=_run_pos(pp,None,res,g,True); pd["pn"]=_run_neg(pn,None,res,g,True)
    pd["hhp"]=_run_pos(hp,None,res,g,True); pd["hhn"]=_run_neg(hn,None,res,g,True)
    all_r[f"production({pm})"] = pd

    for mn in modes:
        fn = COMPS[mn]; md = {}
        md["gp"]=_run_pos(gp,fn,res,g); md["gn"]=_run_neg(gn,fn,res,g)
        md["ap"]=_run_pos(A_POS,fn,res,g); md["anr"]=_run_neg(A_NORES,fn,res,g)
        md["an"]=_run_neg(A_NEG,fn,res,g)
        md["hp"]=_run_pos(H_POS,fn,res,g); md["hn"]=_run_neg(H_NEG,fn,res,g)
        md["pp"]=_run_pos(pp,fn,res,g); md["pn"]=_run_neg(pn,fn,res,g)
        md["hhp"]=_run_pos(hp,fn,res,g); md["hhn"]=_run_neg(hn,fn,res,g)
        all_r[mn] = md
    return all_r

def _sum(md, is_prod=False):
    ap = [r for s in ("gp","ap","hp","pp","hhp") for r in md.get(s,[])]
    an = [r for s in ("gn","an","anr","hn","pn","hhn") for r in md.get(s,[])]
    np_ = max(len(ap),1); nn = max(len(an),1)
    fp = sum(1 for r in an if not r["pass"])
    hfp = sum(1 for r in an if r.get("hi")) if is_prod else 0
    return {"hit":round(sum(r["hit"] for r in ap)/np_,3),"mrr":round(sum(r["mrr"] for r in ap)/np_,3),
        "r5":round(sum(r["r5"] for r in ap)/np_,3),"abstain":sum(1 for r in an if r["pass"]),
        "total":len(an),"fp":fp,"hfp":hfp}

def report(all_r):
    print("="*90)
    print(f"EVAL HARNESS | {len(kb._load_resources())} res | mode={kb._search_mode()} | dense={kb._dense_available()}")
    print("="*90)
    print(f"\n{'Layer':<25}{'Hit@k':<8}{'MRR@10':<8}{'R@5':<8}{'Abstain':<12}{'FP':<5}{'HiFP'}")
    print("-"*72)
    for name,md in all_r.items():
        ip = name.startswith("production")
        s = _sum(md,ip)
        print(f"{name:<25}{s['hit']:<8}{s['mrr']:<8}{s['r5']:<8}{s['abstain']}/{s['total']:<8}{s['fp']:<5}{s['hfp']}")
    for name,md in all_r.items():
        print(f"\n--- {name}: AGENT ---")
        for r in md.get("ap",[]):
            s="PASS" if r["pass"] else "FAIL"
            print(f"  [{s}] {r['label']:<18} n={r['n']:<3} mrr={r['mrr']:.3f} found={r['found']} ids={r['ids'][:5]}")
        for r in md.get("anr",[]):
            s="PASS" if r["pass"] else "FAIL"
            print(f"  [{s}] {r['label']:<18} n={r['n']}" + (f" ids={r['ids']}" if r["ids"] else ""))
        for r in md.get("an",[]):
            s="PASS" if r["pass"] else "FAIL"
            print(f"  [{s}] {r['label']:<18} n={r['n']}" + (f" ids={r['ids']}" if r["ids"] else ""))
        print(f"  Held-out:")
        for r in md.get("hp",[]):
            s="PASS" if r["pass"] else "FAIL"
            print(f"  [{s}] {r['label']:<18} found={r['found']}")
        for r in md.get("hn",[]):
            s="PASS" if r["pass"] else "FAIL"
            print(f"  [{s}] {r['label']:<18} n={r['n']}" + (f" ids={r['ids']}" if r["ids"] else ""))

if __name__=="__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--json",action="store_true")
    ap.add_argument("--mode",choices=list(COMPS.keys()),action="append")
    a = ap.parse_args()
    r = evaluate(a.mode)
    if a.json: json.dump(r,sys.stdout,indent=2,default=str); print()
    else: report(r)
