# every recorded model sentence: what the pass/fail reader alone refuses
import sys,json,glob; R=sys.argv[1]; sys.path[:0]=[R,R+"/tests"]
from _support import catalog
from processguard.server.orchestrator import req_from_dict
from processguard.analysis import run_analysis
from processguard import verifier as V, passfail
import re; cat=catalog(); seen={}; n=0
for f in sorted(glob.glob(R+"/evals/m4/results/dev_hf_*.json")):
    for r in json.load(open(f))["runs"]:
        req=None
        for e in r.get("events",[]):
            if e["type"]=="request.validated" and e["payload"].get("request"): req=e["payload"]["request"]
        if not req: continue
        q=req_from_dict(req); res=run_analysis(cat,q)
        for c in r.get("llm_calls",[]):
            if c.get("stage")!="explain" or not c.get("response_text"): continue
            try: ex=json.loads(c["response_text"])
            except Exception: continue
            for s in ex.get("sections",[]):
                for g in s.get("segments",[]):
                    ab=[]
                    for x in re.split(r"(?<=[.;])\s+",g.get("text","")):
                        w=passfail.problem(x,res.claims,q.constraints,q.scenario_ids,V._scen(),ab); ab=V._scen().findall(x) or ab
                        if passfail._VERB.search(x): n+=1
                        if w: seen.setdefault((w,x),(res.outcome.cls if hasattr(res.outcome,'cls') else '',[(c.metric) for c in q.constraints]))
print(n,"pass/fail sentences, refused",len(seen))
for (w,x),o in list(seen.items())[:40]: print("-",w[:45],"|",x[:240],"|",o)
