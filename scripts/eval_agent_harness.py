#!/usr/bin/env python3
"""Reproducible 4-mode evaluation harness for agent retrieval changes.

Usage: python scripts/eval_agent_harness.py [--json] [--mode MODE]

Frozen corpus checksums (a710de0):
  resources.json:           b30260f6dde068b1376b5129cc17fdce68c7713cac84558e5a0fcbe87240b9db
  graph.json:               9785498ca962bdec5be80cf2386d62ad9e6789ed4f71b6d0556e20c371cc75f8
  resource_embeddings.json: 34e8dfbb9765e1304ee2efd9c5ea712463894dc2b84b59536d58aba068d9a2db
"""
from __future__ import annotations
import argparse, hashlib, json, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import mcp_server as kb

CHECKSUMS = {
    "resources.json": "b30260f6dde068b1376b5129cc17fdce68c7713cac84558e5a0fcbe87240b9db",
    "graph.json": "9785498ca962bdec5be80cf2386d62ad9e6789ed4f71b6d0556e20c371cc75f8",
    "resource_embeddings.json": "34e8dfbb9765e1304ee2efd9c5ea712463894dc2b84b59536d58aba068d9a2db",
}
DIRECT_RE = re.compile(r"^- \*\*id=(\d+)\*\*", re.MULTILINE)
AGENT_POS = [
    {"label":"Q1","query":"testing verification debugging code review security","kind":"skill","expected":[150,162,157],"k":8},
    {"label":"Q2","query":"docker ci github actions testing vitest python unittest","kind":"","expected":[222,137,94,158],"k":8},
    {"label":"Q3","query":"observability telemetry cost attribution finops openrouter kql","kind":"","expected":[195,124,194,223],"k":8},
    {"label":"code-quality","query":"code quality linting static analysis best practices","kind":"","expected":[137],"k":8},
]
AGENT_NEG = [
    {"label":"kubernetes","query":"kubernetes helm chart deployment yaml manifests pod scaling"},
    {"label":"sourdough","query":"sourdough bread baking fermentation flour yeast oven temperature"},
    {"label":"css","query":"css grid flexbox responsive design tailwind bootstrap styling"},
    {"label":"wine","query":"Which AI app can help me pick a good wine for dinner?"},
    {"label":"flights","query":"Is there an agent that books cheap flights and hotels for my vacation?"},
    {"label":"renovation","query":"home renovation plumbing electrical wiring building permits"},
]
HELD_POS = [
    {"label":"security-scan","query":"security scanning vulnerability assessment pentesting code audit","expected":[150,157,162],"k":8},
    {"label":"llm-eval","query":"LLM evaluation metrics benchmarking accuracy testing quality","expected":[41,22],"k":8},
    {"label":"agent-memory","query":"agent memory persistence context window management long-term","expected":[186,182,99],"k":8},
    {"label":"kg","query":"knowledge graph ontology entity extraction relationship mapping","expected":[99,131,132,133,140],"k":8},
]
HELD_NEG = [
    {"label":"terraform","query":"terraform ansible puppet chef infrastructure provisioning cloud"},
    {"label":"accounting","query":"accounting invoicing payroll tax compliance financial reporting"},
    {"label":"game-dev","query":"game development unity unreal engine physics rendering 3d"},
]

def _bm25(q, res, g, k, kind=""): return [r.get("id") for _,r,_ in kb._search_resources(q,res,k)]
def _graph(q, res, g, k, kind=""):
    kb._skip_embeddings = True
    try: r,_,_ = kb._graph_retrieve(q,res,g,k,kind)
    finally: kb._skip_embeddings = False
    return [x.get("id") for _,x,_,_ in r]
def _dense(q, res, g, k, kind=""): return [r[1].get("id") for r in kb._dense_retrieve(q,res,k)]
def _cascade(q, res, g, k, kind=""): return [it["id"] for it in kb._fused_retrieve(q,res,g,k,kind,strategy="cascade")]
MODES = {"bm25":_bm25,"graph":_graph,"dense":_dense,"cascade":_cascade}

def mrr(ids,exp,k=10):
    for i,r in enumerate(ids[:k],1):
        if r in exp: return 1.0/i
    return 0.0
def hit(ids,exp,k): return 1 if set(ids[:k])&set(exp) else 0
def recall(ids,exp,k): return len(set(ids[:k])&set(exp))/len(exp) if exp else 1.0

def evaluate(modes=None):
    res = kb._load_resources(); g = kb._load_graph()
    modes = modes or list(MODES.keys())
    if not kb._dense_available(): modes = [m for m in modes if m not in ("dense","cascade")]
    out = {}
    for mode in modes:
        fn = MODES[mode]; md = {"pos":[],"neg":[],"hpos":[],"hneg":[]}
        for c in AGENT_POS:
            rs = res if not c["kind"] else [r for r in res if c["kind"] in r.get("kinds",[])]
            ids = fn(c["query"],rs,g,c["k"],c["kind"]); exp=c["expected"]
            md["pos"].append({"label":c["label"],"ids":ids[:c["k"]],"n":len(ids),
                "hit":hit(ids,exp,c["k"]),"mrr":round(mrr(ids,exp),3),"r5":round(recall(ids,exp,5),2),
                "found":sorted(set(exp)&set(ids[:c["k"]]))})
        fp=0
        for c in AGENT_NEG:
            ids = fn(c["query"],res,g,10)
            if ids: fp+=1
            md["neg"].append({"label":c["label"],"n":len(ids),"ids":ids[:5]})
        hfp=0
        for c in AGENT_NEG:
            o = kb.query_kb(query=c["query"],max_results=10)
            if "confidence: high" in o: hfp+=1
        for c in HELD_POS:
            ids = fn(c["query"],res,g,c["k"]); exp=c["expected"]
            f=sorted(set(exp)&set(ids[:c["k"]]))
            md["hpos"].append({"label":c["label"],"ids":ids[:c["k"]],"found":f,"pass":bool(f)})
        for c in HELD_NEG:
            ids = fn(c["query"],res,g,10)
            md["hneg"].append({"label":c["label"],"n":len(ids),"ids":ids[:5]})
        p=md["pos"]; n=md["neg"]
        md["sum"] = {"mode":mode,"hit8":round(sum(x["hit"] for x in p)/max(len(p),1),2),
            "mrr10":round(sum(x["mrr"] for x in p)/max(len(p),1),3),
            "r5":round(sum(x["r5"] for x in p)/max(len(p),1),2),
            "abstain":sum(1 for x in n if x["n"]==0),"fp":fp,
            "fp%":round(fp/max(len(n),1),2),"hfp":hfp}
        out[mode] = md
    return out

def report(out):
    print("="*80)
    print(f"AGENT EVAL | {len(kb._load_resources())} res | mode={kb._search_mode()} | dense={kb._dense_available()}")
    mm = []
    for name,exp in CHECKSUMS.items():
        p = kb.DATA_DIR/name
        if not p.exists(): mm.append(f"{name}: MISSING"); continue
        a = hashlib.sha256(p.read_bytes()).hexdigest()
        if a!=exp: mm.append(f"{name}: MISMATCH")
    print("Corpus:", "VERIFIED" if not mm else "; ".join(mm))
    print("="*80)
    print(f"\n{'Mode':<10}{'Hit@8':<8}{'MRR':<8}{'R@5':<8}{'Abst':<8}{'FP':<5}{'FP%':<8}{'HiFP'}")
    print("-"*60)
    for d in out.values():
        s=d["sum"]
        print(f"{s['mode']:<10}{s['hit8']:<8}{s['mrr10']:<8}{s['r5']:<8}{s['abstain']}/{len(d['neg']):<4}{s['fp']:<5}{s['fp%']:<8}{s['hfp']}")
    for mode,d in out.items():
        print(f"\n--- {mode.upper()} ---")
        for p in d["pos"]:
            s="PASS" if p["found"] else "FAIL"
            print(f"  [{s}] {p['label']:<15} n={p['n']:<3} hit={p['hit']} mrr={p['mrr']:.3f} r5={p['r5']:.2f} found={p['found']} ids={p['ids'][:5]}")
        for n in d["neg"]:
            s="PASS" if n["n"]==0 else "FAIL"
            print(f"  [{s}] {n['label']:<15} n={n['n']}" + (f" ids={n['ids']}" if n["ids"] else ""))
        for h in d["hpos"]:
            s="PASS" if h["pass"] else "FAIL"
            print(f"  [{s}] {h['label']:<20} found={h['found']}")
        for h in d["hneg"]:
            s="PASS" if h["n"]==0 else "FAIL"
            print(f"  [{s}] {h['label']:<20} n={h['n']}" + (f" ids={h['ids']}" if h["ids"] else ""))

if __name__=="__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--json",action="store_true")
    ap.add_argument("--mode",choices=list(MODES.keys()),action="append")
    a = ap.parse_args()
    r = evaluate(a.mode)
    if a.json: json.dump(r,sys.stdout,indent=2,default=str); print()
    else: report(r)
