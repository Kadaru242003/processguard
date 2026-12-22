# quantities of scenarios through the whole verifier: every number and comparison, and amounts that are not a number
import sys,copy,itertools; R=sys.argv[1]; sys.path[:0]=[R,R+"/tests"]
sys.path.append(__file__.rsplit("/tools/",1)[0]+"/tests")   # the sentence helpers, when the code under test is older than they are
from collections import Counter
import types, processguard
for m in("binding","passfail"):
    try: __import__("processguard."+m)
    except ImportError: sys.modules["processguard."+m]=types.ModuleType(m); setattr(processguard,m,sys.modules["processguard."+m])   # older code has neither
from test_final_review import Quantities,NUMBERS,COMPARE,UNREADABLE
from processguard.request import AnalysisRequest,Constraint,Objective
T,A=Counter(),Counter(); ex=[]; t=Quantities("test_all_but_and_one_of"); t.setUp()
SHAPES={"goal":dict(objective=Objective("OCI")),"limits only":{},"limits and comparison":dict(comparison_requested=True)}
few=[(w,n) for w,n in NUMBERS if n<=12 and w!="0"]
for (nm,k),days in itertools.product(SHAPES.items(),t.LIMITS):
    t.analyse(constraints=(Constraint("viol_days_SNH","<=",days),),**k); rows=[c for c in t.a.claims if c.type=="constraint_result"]
    t.refs=[c.claim_id for c in rows]; p=sum(c.constraint["pass"] for c in rows)
    X=[(f"{h}{w} scenarios meet the ammonia limit.",f(p,n)) for (w,n),(h,f) in itertools.product(few,COMPARE)]
    X+=[(f"{h}{w} scenarios fail the ammonia limit.",f(3-p,n)) for (w,n),(h,f) in itertools.product(few[:13],COMPARE)]
    X+=[(f"All but {w} scenarios meet the ammonia limit.",p==3-n) for w,n in few[:13]]
    X+=[(f"{q} {v} the ammonia limit.",None) for q in UNREADABLE for v in("meet","fail")]
    for s,true in X:
        s=s[0].upper()+s[1:]; ok=t.accepted(s); key="cannot be read" if true is None else "true" if true else "false"
        T[key]+=1; A[key]+=ok
        if ok and key!="true": ex.append((nm,days,s))
for k in("false","cannot be read","true"): print(k,"accepted",A[k],"of",T[k])
for e in ex[:12]: print("FALSE ACCEPTED",e)
