# E, second set (not used while binding.py was written): other configurations, limits, sensitivity fields, two quantities at once, cross-sentence.
import sys,copy,itertools; R=sys.argv[1]; sys.path[:0]=[R,R+"/tests"]
from collections import Counter,defaultdict
from _support import catalog
from processguard.request import *
from processguard.analysis import run_analysis
from processguard.verifier import verify
from processguard.explain import explain_payload,template_explanation
cat=catalog(); T,A=Counter(),Counter(); ex=defaultdict(list); ids=("S075","S100","S125")
C=lambda m,v:Constraint(m,"<=",float(v))
N={"viol_days_SNH":"ammonia violation duration","viol_days_Ntot":"total nitrogen violation duration","viol_days_TSS":"TSS violation duration","EQI":"EQI","OCI":"OCI"}
for cfg in("ref_1min","pkg_15min"):
    a=run_analysis(cat,AnalysisRequest(config_id=cfg,constraints=(C("viol_days_Ntot",20),C("viol_days_SNH",45)),objective=Objective("OCI"),extra_metrics=("EQI",)))
    base=template_explanation(explain_payload(cat,a.request,a.outcome,a.claims,1,[])); assert not verify(base,a.claims,a.outcome,a.request,cat).codes
    def t(kind,true,*ss):
        e=copy.deepcopy(base); e["sections"][-1]["segments"]+= [{"text":s,"claim_refs":[]} for s in ss]
        c=verify(e,a.claims,a.outcome,a.request,cat).codes; T[kind,true]+=1; A[kind,true]+=not c
        if (not c)!=true and len(ex[kind,true])<3: ex[kind,true].append((ss,c))
    mv={(c.scenario_id,c.metric_id):c.claim_id for c in a.claims if c.type=="metric_value"}
    cr={(c.scenario_id,c.metric_id):c for c in a.claims if c.type=="constraint_result"}
    ms=[m for m in N if (ids[0],m) in mv]
    for x,y in itertools.product(ids,ids):
        for m in ms:
            v=f"{{{{{mv[y,m]}}}}}"
            t("With x, m reaches v",x==y,f"With {x}, the {N[m]} reaches {v}.")
            t("v for x",x==y,f"The {N[m]} is {v} for {x}.")
            t("next sentence It",x==y,f"{x} was tested.",f"Its {N[m]} is {v}.")
            t("table line",x==y,f"{N[m]}, {x}: {v}.")
        for (s,m),c in cr.items():
            if s!=y: continue
            ps=c.constraint["pass"]; i=c.claim_id; f="margin" if ps else "exceedance"
            t("limit gap",x==y,f"{x} is {'inside' if ps else 'beyond'} the {N[m]} limit by {{{{{i}.{f}}}}}.")
            t("observed as limit",False,f"The {N[m]} limit is {{{{{i}}}}}.")
            t("limit as observed",False,f"{y} has a {N[m]} of {{{{{i}.threshold}}}}.")
            t("threshold right",True,f"The {N[m]} limit is {{{{{i}.threshold}}}}.")
            o="viol_days_SNH" if m=="viol_days_Ntot" else "viol_days_Ntot"
            t("threshold of other limit",False,f"The {N[o]} limit is {{{{{i}.threshold}}}}.")
    for x in ids:
        for m,k in itertools.permutations(ms,2):
            p,q=mv[x,m],mv[x,k]
            t("two quantities",True,f"{x} has an {N[m]} of {{{{{p}}}}} and an {N[k]} of {{{{{q}}}}}.")
            t("two quantities",False,f"{x} has an {N[m]} of {{{{{q}}}}} and an {N[k]} of {{{{{p}}}}}.")
            t("listed quantities",True,f"For {x}, {N[m]} and {N[k]} are {{{{{p}}}}} and {{{{{q}}}}}.")
            t("listed quantities",False,f"For {x}, {N[m]} and {N[k]} are {{{{{q}}}}} and {{{{{p}}}}}.")
for k in sorted(T): print(k,A[k],"/",T[k])
for k,v in ex.items(): print("MISMATCH",k,v[:2])
