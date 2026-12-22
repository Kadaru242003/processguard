import sys,json,glob; R=sys.argv[1]; sys.path[:0]=[R,R+"/tests",R+"/evals"]
from collections import Counter
from _support import catalog
from processguard.server.orchestrator import req_from_dict
from processguard.analysis import run_analysis
from processguard.verifier import verify
from processguard.compose import keep_verified_sections
from processguard import explain as X
cat=catalog(); n=Counter(); sec=Counter(); ex=[]
for f in sorted(glob.glob(R+"/evals/m4/results/dev_hf_*.json")):
    for r in json.load(open(f))["runs"]:
        req=None
        for e in r.get("events",[]):
            if e["type"]=="request.validated" and e["payload"].get("request"): req=e["payload"]["request"]
        c=[c for c in r.get("llm_calls",[]) if c.get("stage")=="explain" and c.get("response_text")]
        if not req or not c: continue
        q=req_from_dict(req); res=run_analysis(cat,q); e=json.loads(c[-1]["response_text"])
        for s in e["sections"]:
            for g in s["segments"]: g["text"]=X.humanize_metric_ids(g["text"])
        n["runs"]+=1; n["whole"]+=verify(e,res.claims,res.outcome,q,cat).status=="pass"
        k=keep_verified_sections(e,cat,q,res.outcome,res.claims); n["some kept"]+=bool(k); n["sections"]+=len(e["sections"]); n["kept"]+=len(k[1]) if k else 0
        if k:
            for i in k[1]: sec[i]+=1
            assert verify(k[0],res.claims,res.outcome,q,cat).status=="pass"
            if len(ex)<3: ex.append(X.render_parts(k[0],k[1],{c.claim_id:c for c in res.claims},res.outcome.headline))
print(dict(n),dict(sec)); print("\n\n".join(ex)[:3800])
