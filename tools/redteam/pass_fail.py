# pass/fail statements built from a truth table; two limits, wording not used while passfail.py was written
import sys,itertools; R=sys.argv[1]; sys.path[:0]=[R,R+"/tests"]
sys.path.append(__file__.rsplit("/tools/",1)[0]+"/tests")   # the sentence helpers, when the code under test is older than they are
from test_redteam import *
from collections import Counter
t=RankingClaims("test_a_denied_optimum_is_not_a_claimed_one"); t.setUp(); T,A=Counter(),Counter(); ex=[]
def codes(s,r):
    e=copy.deepcopy(t.base); e["sections"][-1]["segments"].append({"text":s,"claim_refs":r}); return verify(e,t.a.claims,t.a.outcome,t.a.request,t.cat).codes
for n,(h,k) in enumerate(((40.,20.),(40.,30.),(1.,1.),(360.,360.),(360.,0.6),(5.,300.))):
    t.analyse(constraints=(Constraint("viol_days_SNH","<=",h),Constraint("viol_days_Ntot","<=",k)),objective=Objective("OCI"))
    cr=[c for c in t.a.claims if c.type=="constraint_result"]; refs=[c.claim_id for c in cr]
    p={(c.scenario_id,c.constraint["index"]):c.constraint["pass"] for c in cr}
    U=set(IDS); a={s for s in IDS if p[s,0]}; b={s for s in IDS if p[s,1]}; both=a&b; none=U-(a|b)
    X=[("Not a single scenario satisfies both constraints.",not both),("All of the scenarios satisfy the ammonia constraint.",a==U),("The total nitrogen constraint is satisfied by all three scenarios.",b==U),
     ("The ammonia constraint fails in every scenario.",not a),("No scenario passes the total nitrogen constraint.",not b),("Two of the scenarios pass the ammonia constraint.",len(a)==2),("Exactly one scenario satisfies both constraints.",len(both)==1),
     ("At least one scenario satisfies both constraints.",bool(both)),("Not every scenario passes the ammonia constraint.",a!=U),("No scenario fails the ammonia constraint.",a==U),("Every scenario fails at least one constraint.",not both),("The ammonia constraint is not satisfied in any scenario.",not a)]
    for s in IDS:
        X+=[(f"Only {s} satisfies both constraints.",both=={s}),(f"{s} is the only scenario that passes the ammonia constraint.",a=={s}),(f"{s} satisfies both constraints.",s in both),(f"{s} fails both constraints.",s in none),(f"{s} satisfies neither constraint.",s in none),
          (f"{s} passes the ammonia constraint but fails the total nitrogen constraint.",s in a-b),(f"{s} passes the total nitrogen constraint and fails the ammonia constraint.",s in b-a),(f"All scenarios except {s} pass the ammonia constraint.",a==U-{s}),(f"The ammonia constraint is satisfied only by {s}.",a=={s}),
          (f"{s} does not satisfy the total nitrogen constraint.",s not in b),(f"{s} is the sole scenario that satisfies all constraints.",both=={s}),(f"The other scenarios pass, while {s} fails the ammonia constraint.",False if s in a else None),(f"{s} violates no constraint.",s in both),(f"{s} exceeds one of the limits.",s not in both)]
    for x,y in itertools.combinations(IDS,2):
        X+=[(f"Both {x} and {y} pass the ammonia constraint.",{x,y}<=a),(f"Neither {x} nor {y} satisfies the total nitrogen constraint.",not {x,y}&b),(f"{x} passes the ammonia constraint, and so does {y}.",{x,y}<=a),(f"{x} satisfies both constraints, whereas {y} fails both constraints.",x in both and y in none)]
    for s,tr in X:
        if tr is None: continue
        c=codes(s,refs); T[tr]+=1; A[tr]+=not c
        if (not c)!=tr: ex.append((n,tr,s,c))
print("false accepted",A[False],"/",T[False]," true accepted",A[True],"/",T[True])
for e in [e for e in ex if not e[1]][:25]+[e for e in ex if e[1]][:25]: print(e)
