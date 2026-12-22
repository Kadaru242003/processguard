# B: random walks over clarification answers. The model of the truth is kept beside the system and compared every turn.
import sys,json,random; R,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); sys.path[:0]=[R,R+"/tests"]
from collections import Counter
import _m2
from processguard import clauses as L
from processguard.server.orchestrator import Orchestrator
from processguard.request import RequestValidationError
rnd=random.Random(seed); T=Counter(); bad=[]
Q=["Keep ammonia violations under 50 days provided the effluent colour stays clear and there is no foam.",
 "Compare run seven and case nine with S100, unless the sludge bulks.",
 "Which scenario is gentler on fish and which is nicer to operate, with no odd smell from the grit?",
 "Keep total nitrogen violations below 200 days, cap the return sludge pumping at 400 m3/d and keep the river healthy.",
 "Keep ammonia violations low and your blowers quiet.",
 "Rank by OCI as long as the neighbours sleep and the digester copes."]
M=["viol_days_SNH","viol_days_Ntot","viol_days_TSS"]
for n in range(N):
    q=rnd.choice(Q); s,o=_m2.mem_orch(); a=o.create(q,None,review_before_run=False); o.run(a)
    excluded,seen,limits,cfg,scen,log=set(),{},{},None,None,[]
    def fail(k,x=""): T[k]+=1; bad.append((k,q,log[-5:],str(x)[:260]))
    for t in range(9):
        row=s.get(a); i=json.loads(row["interpreted_json"]); items={x["id"]:x for x in L.ledger(i)}
        for k,x in seen.items():
            if k not in items or items[k]["text"]!=x: fail("ITEM LOST",x)
        for k,x in items.items(): seen.setdefault(k,x["text"])
        for k in excluded:
            if items.get(k,{}).get("status")!="excluded": fail("EXCLUSION LOST",items.get(k))
        if row["state"]!="AWAITING_CLARIFICATION": break
        op=[k for k,x in items.items() if x["status"]=="open"]; f={}; act=rnd.choice(["exclude","exclude","one of many","cfg","scen","limit","goal","bad id","bad limit","index","bad index","restart","empty","re-open","twice"])
        if act in("exclude","one of many") and op: f={"clauses":{rnd.choice(op):{"action":"exclude"}}}
        elif act=="cfg": f={"config_id":rnd.choice(["ref_1min","pkg_1min","pkg_15min"])}
        elif act=="scen": f={"scenario_ids":rnd.choice([["S075","S100"],["S100","S125"],["S075"]])}
        elif act=="limit": f={"constraints":[{"metric":rnd.choice(M),"operator":"<=","value":rnd.choice([5,60,210])}]}
        elif act=="goal": f={"objective":rnd.choice(["EQI","OCI"])}
        elif act=="bad id": f={"clauses":{"q99":{"action":"exclude"}}}
        elif act=="bad limit": f={"constraints":[{"metric":"viol_days_SNH","operator":"<=","value":rnd.choice([9999,-1,"x"])}]}
        elif act=="re-open" and excluded: f={"clauses":{rnd.choice(sorted(excluded)):rnd.choice([{"action":"goal","metric":"EQI"},{"action":"limit","metric":"viol_days_TSS","operator":"<=","value":5},{"action":"nonsense"}])}}
        elif act=="restart": s2=s; o=Orchestrator(s2,o.cat,provider=getattr(o,"provider",None)); log.append("restart"); T["restarts"]+=1; continue
        ans={"form":f} if act not in("index","bad index") else {str(rnd.randrange(4)):rnd.choice([40,"EQI","AE"]) if act=="index" else rnd.choice([9999,"zzz",None,-3])}
        before=row["interpreted_json"]; log.append((act,ans)); T["turns"]+=1
        try: o.clarify(a,ans)
        except (RequestValidationError,ValueError,KeyError) as e:
            T["refused answers"]+=1
            if type(e) is KeyError: fail("KEYERROR",e)
            if s.get(a)["interpreted_json"]!=before: fail("REFUSED BUT CHANGED")
            continue
        except Exception as e: fail("CRASH "+type(e).__name__,e); break
        if act=="re-open" and f:
            k=next(iter(f["clauses"]))
            now={x["id"]:x["status"] for x in L.ledger(json.loads(s.get(a)["interpreted_json"]))}.get(k)
            if now!="excluded": excluded.discard(k); T["user changed an exclusion"]+=1
        elif act in("exclude","one of many") and op: excluded.add(next(iter(f["clauses"])))
        elif act=="cfg": cfg=f["config_id"]
        elif act=="scen": scen=f["scenario_ids"]
        elif act=="limit": c=f["constraints"][0]; limits={c["metric"]:float(c["value"])}
    row=s.get(a); T[row["state"]]+=1
    if row["state"] in("COMPLETED","COMPLETED_FALLBACK"):
        i=json.loads(row["interpreted_json"]); r=json.loads(row["request_json"]); items=L.ledger(i); T["completed"]+=1
        if any(x["status"]=="open" for x in items): fail("RAN WHILE OPEN")
        have={c["metric"]:c["value"] for c in r["constraints"]}
        for m,v in limits.items():
            if have.get(m)!=v: fail("LIMIT LOST",(limits,have))
        if cfg and r["config_id"]!=cfg: fail("CONFIG LOST",(cfg,r["config_id"]))
        if scen and sorted(r["scenario_ids"])!=sorted(scen): fail("SCENARIOS LOST",(scen,r["scenario_ids"]))
        b=o.bundle(a); head=b["outcome"]["headline"]
        for x in items:
            if x["status"]=="excluded" and x["text"]:
                T["exclusions disclosed"]+=1
                for w,txt in(("headline",head),("report",b["deterministic_report_md"]),("final",b["final_report_md"]),("bundle",json.dumps(b["request"].get("clauses",""),ensure_ascii=False))):
                    if x["text"].rstrip(".") not in txt.replace('\\"','"'): fail("EXCLUSION NOT IN "+w,x["text"])
print(seed,dict(T)); sh=Counter()
for b in bad:
    sh[b[0]]+=1
    if sh[b[0]]<=2: print("  ",b)
