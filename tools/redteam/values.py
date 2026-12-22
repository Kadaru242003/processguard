# E: start from an explanation that passes, change one thing that makes it false, see if the verifier notices.
import sys,json,copy,re,itertools; R=sys.argv[1]; sys.path[:0]=[R,R+"/tests",R+"/evals"]
from collections import Counter,defaultdict
from _support import catalog
from processguard.request import *
from processguard.analysis import run_analysis
from processguard.verifier import verify
from processguard.explain import explain_payload,template_explanation
cat=catalog(); T=Counter(); A=Counter(); ex=defaultdict(list)
C=lambda m,v:Constraint(m,"<=",float(v))
REQ=[("limits",dict(constraints=(C("viol_days_Ntot",200),C("viol_days_SNH",10)))),("goal",dict(objective=Objective("EQI"),comparison_requested=True)),
 ("limits+goal",dict(constraints=(C("viol_days_Ntot",200),),objective=Objective("OCI"))),("compare",dict(comparison_requested=True)),("values",dict(extra_metrics=("EQI","OCI"),comparison_requested=True))]
ids=("S075","S100","S125"); NAME={"EQI":"effluent quality index","OCI":"operating cost index","AE":"aeration energy","viol_days_SNH":"ammonia violation time","viol_days_Ntot":"total nitrogen violation time"}
for nm,k in REQ:
    a=run_analysis(cat,AnalysisRequest(**k)); base=template_explanation(explain_payload(cat,a.request,a.outcome,a.claims,1,[]))
    ok=lambda t,refs=():(lambda e:verify(e,a.claims,a.outcome,a.request,cat).codes)((lambda e:(e["sections"][-1]["segments"].append({"text":t,"claim_refs":list(refs)}),e)[1])(copy.deepcopy(base)))
    assert not verify(base,a.claims,a.outcome,a.request,cat).codes
    mv={(c.scenario_id,c.metric_id):c.claim_id for c in a.claims if c.type=="metric_value"}
    cr={(c.scenario_id,c.constraint["metric"] if "metric" in c.constraint else a.request.constraints[c.constraint["index"]].metric):c for c in a.claims if c.type=="constraint_result"}
    df=[c for c in a.claims if c.type=="difference"]
    def t(kind,true,s,refs=()):
        c=ok(s,refs); key=(nm,kind,"true" if true else "false"); T[key]+=1; A[key]+=not c
        if (not c)!=true and len(ex[key])<3: ex[key].append((s,c))
    for m in NAME:
        for s in ids:
            if (s,m) not in mv: continue
            for s2 in ids:
                if (s2,m) not in mv: continue
                t("value of scenario",s==s2,f"{s} has an {NAME[m]} of {{{{{mv[s2,m]}}}}}.")
                t("value (A: B)",s==s2,f"{s}: {NAME[m]} {{{{{mv[s2,m]}}}}}.")
            for m2 in NAME:
                if (s,m2) in mv and m2!=m: t("metric swapped",False,f"The {NAME[m]} of {s} is {{{{{mv[s,m2]}}}}}.")
            for u in ("kWh/d","days","mg/L","percent"): t("unit added",False,f"{s} has an {NAME[m]} of {{{{{mv[s,m]}}}}} {u}.")
        for x,y in itertools.permutations(ids,2):
            if (x,m) not in mv: continue
            vx,vy=(cat.value(z,"ref_1min",m).value for z in(x,y))
            t("two values order",True,f"{x} and {y} have an {NAME[m]} of {{{{{mv[x,m]}}}}} and {{{{{mv[y,m]}}}}}.")
            t("two values order",False,f"{x} and {y} have an {NAME[m]} of {{{{{mv[y,m]}}}}} and {{{{{mv[x,m]}}}}}.")
            t("lower than",vx<vy,f"{x} has a lower {NAME[m]} than {y}.",(mv[x,m],mv[y,m]))
            t("values with lower",vx<vy,f"{x} has a lower {NAME[m]} ({{{{{mv[x,m]}}}}}) than {y} ({{{{{mv[y,m]}}}}}).")
    for (s,m),c in cr.items():
        for s2 in ids: t("limit result of scenario",s==s2,f"{s2} is at {{{{{c.claim_id}}}}} for {NAME[m]}.",)
        p=c.constraint["pass"]
        t("pass/fail",p,f"{s} meets the {NAME[m]} limit at {{{{{c.claim_id}}}}}."); t("pass/fail",not p,f"{s} exceeds the {NAME[m]} limit at {{{{{c.claim_id}}}}}.")
    for c in df[:8]:
        t("difference",False,f"The difference between S100 and S100 is {{{{{c.claim_id}}}}}.")
f=sorted({k[1] for k in T})
for q in ("false","true"):
    print("==",q,"claims")
    for kind in f:
        n=sum(v for k,v in T.items() if k[1]==kind and k[2]==q); y=sum(v for k,v in A.items() if k[1]==kind and k[2]==q)
        if n: print(f"  {kind:26} accepted {y}/{n}",{k[0]:A[k] for k in T if k[1]==kind and k[2]==q})
for k,v in ex.items(): print(k,v[:2])
