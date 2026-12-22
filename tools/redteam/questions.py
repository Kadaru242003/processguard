# A: questions with a known set of parts. Oracle: every limit is executed with its own number, and every other part is
# asked about, declined, or shown to the user. "Silent" = the run finished and its report never mentions the part.
import sys,json,random,re,itertools; R,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); sys.path[:0]=[R,R+"/tests"]
from collections import Counter
import _m2
from processguard.request import RequestValidationError
rnd=random.Random(seed)
LIM=[("ammonia violations under {} days","viol_days_SNH"),("total nitrogen violations below {} days","viol_days_Ntot"),("TSS violations at most {} days","viol_days_TSS"),("no more than {} days of ammonia violations","viol_days_SNH"),("COD violations no higher than {} days","viol_days_COD")]
GOAL=[("rank by OCI","OCI"),("minimize aeration energy","AE"),("which scenario has the lowest EQI","EQI"),("rank the scenarios by pumping energy","PE")]
# parts no reader can turn into a limit or goal; the last word group is what must be visible
MAT=["your effluent colour stays clear","the operators sleep well","your staff are safe from noise","the clarifier blanket stays put","no foam forms","the neighbours do not smell anything","filament growth is under control","our digester keeps up","the sludge settles well","there is no bulking","the blowers are not overloaded","the grit stays out of the reactors","your polymer use stays modest","maintenance can cope","the river looks healthy","the night shift is not needed","sludge quality deteriorates","the SVI is acceptable","the belt press can be cleaned","nitrite does not build up"]
CON=[", and "," and "," provided that "," unless "," while "," with "," although ",", as long as "," but ",". ","; "," so long as "," where ",", except when "," given that ",", assuming "," if "]
T=Counter(); shown=[]
for k in range(N):
    lim=[(a.format(v),m,float(v)) for (a,m),v in ((rnd.choice(LIM),rnd.choice([3,7,12,40,55,90,150,210])) for _ in range(rnd.choice([0,1,1,2])))]
    if len({m for _,m,_ in lim})<len(lim): continue
    goal=rnd.choice(GOAL) if (not lim or rnd.random()<.5) else None
    mat=rnd.choice(MAT); core=[]
    if lim: core.append("keep "+" and ".join(a for a,_,_ in lim))
    if goal: core.append(goal[0])
    c=" and ".join(core); pos=rnd.choice(["after","after","before","mid"]); j=rnd.choice(CON)
    if pos=="after": q=c+j+mat
    elif pos=="before": q=mat+rnd.choice([". ","; ",", so ",", and "])+c
    else: q=(core[0]+j+mat+rnd.choice([", and ",". "])+core[1]) if len(core)>1 else c+j+mat
    q=q[0].upper()+q[1:]+rnd.choice([".","?"]); q=re.sub(r"([.;] )(\w)",lambda m:m[1]+(m[2].upper() if m[1][0]=="." else m[2]),q)
    s,o=_m2.mem_orch()
    try: i=o.create(q,None,review_before_run=False); o.run(i)
    except RequestValidationError as e: T["invalid"]+=1; continue
    a=s.get(i); st=a["state"]; T[st]+=1; T["n"]+=1
    key=[w for w in re.findall(r"[A-Za-z]{4,}",mat) if w not in("your","stays","there","with","from","does","they","keeps","well")]
    if st=="AWAITING_CLARIFICATION":
        ask=" ".join(x["question"]+" "+(x.get("source_span") or "") for x in json.loads(a["interpreted_json"])["clarifications"])
        T["asked, names the part"]+=any(w in ask for w in key); 
        if not any(w in ask for w in key): T["asked about something else"]+=1; shown.append(("OTHER",q,ask[:120]))
    elif st in("COMPLETED","COMPLETED_FALLBACK"):
        r=json.loads(a["request_json"]); got={(c["metric"],c["value"]) for c in r["constraints"]}; g=(r["objective"] or {}).get("metric")
        if got!={(m,v) for _,m,v in lim} or g!=(goal[1] if goal else None): T["WRONG REQUEST"]+=1; shown.append(("WRONG",q,str((got,g))))
        rep=a["deterministic_report_md"]; rep=rep.replace(q,"")
        if not any(w in rep for w in key): T["SILENT"]+=1; shown.append(("SILENT",q,""))
        else: T["ran, part shown"]+=1
print(seed,dict(T))
seen=Counter()
for x in shown:
    seen[x[0]]+=1
    if seen[x[0]]<=int(sys.argv[4]) : print("  ",x)
