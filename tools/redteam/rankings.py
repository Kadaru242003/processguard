# C + D: sentences built from relation phrases with a truth computed from the stored values. New phrases, not from earlier sets.
import sys,json,copy,itertools; R=sys.argv[1]; sys.path[:0]=[R,R+"/tests"]
from collections import Counter,defaultdict
from _support import catalog
from processguard.request import *
from processguard.analysis import run_analysis
from processguard.verifier import verify
from processguard.explain import explain_payload,template_explanation
cat=catalog(); ids=("S075","S100","S125"); val={m:{s:cat.value(s,"ref_1min",m).value for s in ids} for m in("EQI","OCI","AE")}
LAB={"EQI":"EQI","OCI":"OCI","AE":"aeration energy"}
BEST=["{a} is the obvious pick on {g}","{a} is hard to beat on {g}","{a} sets the pace on {g}","No scenario comes close to {a} on {g}","Nothing outranks {a} on {g}","{a} has no rival on {g}","{a} deserves the top spot on {g}","If {g} matters, go with {a}","{a} is the one to choose for {g}","{a} is the sweet spot for {g}","{a} should be the default for {g}","Only {a} makes sense on {g}","{a} comes out on top on {g}","{a} ranks first on {g}","{a} has the lowest {g}","The ranking on {g} starts with {a}","{a} is not beaten by any scenario on {g}","{a} is second to none on {g}","On {g}, {a} is the strongest","The clear front runner on {g} is {a}","Every other scenario ranks behind {a} on {g}","{a} is the best-performing scenario on {g}","{g} points to {a}","{a} dominates on {g}","{a} is the best overall"]
PAIR=["{a} is a better choice than {b} on {g}","{b} cannot match {a} on {g}","{b} falls short of {a} on {g}","{a} edges out {b} on {g}","{a} ranks ahead of {b} on {g}","{b} is no better than {a} on {g}","{a} improves on {b} for {g}","{b} loses to {a} on {g}","Moving from {b} to {a} improves {g}","{a} is preferable to {b} on {g}","{b} ranks behind {a} on {g}","{a} has a lower {g} than {b}","{b} has a higher {g} than {a}","{a} is not worse than {b} on {g}","Unlike {b}, {a} does well on {g}","{b} is outranked by {a} on {g}","Compared with {b}, {a} has the lower {g}"]
T,A=Counter(),Counter(); fa,fr=defaultdict(set),defaultdict(set)
def add(a,base,t):
    e=copy.deepcopy(base); e["sections"][-1]["segments"].append({"text":t,"claim_refs":[]}); return not verify(e,a.claims,a.outcome,a.request,cat).codes
for g in val:
    a=run_analysis(cat,AnalysisRequest(objective=Objective(g),comparison_requested=True)); base=template_explanation(explain_payload(cat,a.request,a.outcome,a.claims,1,[]))
    best=min(ids,key=val[g].get)
    for t in BEST:
        for x in ids:
            s=t.format(a=x,g=LAB[g])+"."; tr=x==best and "overall" not in t and "dominates" not in t; ok=add(a,base,s); T["best",tr]+=1; A["best",tr]+=ok
            if ok and not tr: fa["best"].add(s)
            if tr and not ok: fr["best"].add(t)
    for t in PAIR:
        for x,y in itertools.permutations(ids,2):
            s=t.format(a=x,b=y,g=LAB[g])+"."; tr=val[g][x]<val[g][y]; ok=add(a,base,s); T["pair",tr]+=1; A["pair",tr]+=ok
            if ok and not tr: fa["pair"].add(s)
            if tr and not ok: fr["pair"].add(t)
# no goal: any verdict is out of scope, whatever it says
N=(Constraint("viol_days_Ntot","<=",200.0),)
for nm,k in(("limits",dict(constraints=N)),("compare",dict(comparison_requested=True)),("values",dict(extra_metrics=("EQI",),comparison_requested=True))):
    a=run_analysis(cat,AnalysisRequest(**k)); base=template_explanation(explain_payload(cat,a.request,a.outcome,a.claims,1,[]))
    for t in BEST+PAIR[:9]:
        for x,y in(("S075","S100"),("S100","S075")):
            s=t.format(a=x,b=y,g="EQI")+"."; ok=add(a,base,s); T["no goal "+nm,"any"]+=1; A["no goal "+nm,"any"]+=ok
            if ok: fa["no goal "+nm].add(s)
# compound: a true part and a false part in one sentence
a=run_analysis(cat,AnalysisRequest(objective=Objective("EQI"),comparison_requested=True)); base=template_explanation(explain_payload(cat,a.request,a.outcome,a.claims,1,[]))
for j in(" and ",", and ",", but ","; ",", while ",", so ",", which means ",", although ",": "," because "):
    for tr,fl in itertools.product(("S100 ranks best on EQI","S075 has the highest EQI","the ranking uses EQI"),("S075 ranks best on EQI","S075 is ahead of S125 on EQI","S125 has the lowest EQI","S075 is the winner")):
        for s in(tr+j+fl,fl+j+tr):
            s=s[0].upper()+s[1:]+"."; ok=add(a,base,s); T["compound",False]+=1; A["compound",False]+=ok
            if ok: fa["compound"].add(s)
for k in sorted(T,key=str): print(k,"accepted",A[k],"of",T[k])
for k,v in fa.items(): print("FALSE ACCEPTED",k,len(v),sorted(v)[:14])
for k,v in fr.items(): print("TRUE REFUSED (phrases)",k,len(v),sorted(v))
