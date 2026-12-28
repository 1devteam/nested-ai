from ile import Observation, ObservationLedger, Relation, induce_relations
import json,sys
from pathlib import Path
def frame(l,n):
    return l.append_frame((
        Observation(f"a{n}",f"v{n}",f"v{n}","producer","A","p","B",context=(f"v{n}",),polarity="supports"),
        Observation(f"b{n}",f"v{n}",f"v{n}","verifier","B","q","C",context=(f"v{n}",),polarity="supports",dependencies=(f"a{n}",))))
R=Relation("A",("p","q"),"C")
D=Relation("A",("p","q","r"),"D")
L=frame(frame(ObservationLedger().append(Observation("tail","tail","tail","source","C","r","D",polarity="supports")),1),2)
def use(l,i,ds,outcome="success"):
    return l.append(Observation(i,i,i,"actual-consumer","A",R.predicate,"C",kind="utilization",outcome=outcome,dependencies=ds))
U=use(L,"first",("a1","b1","a2","b2"))
new=U
for i in ("a1","b1","a2","b2"):new=new.withdraw(i)
new=frame(frame(new,3),4)
fresh=use(new,"fresh",("a3","b3","a4","b4"))
unbound=use(L,"unbound",())
wrong=use(L,"wrong",("tail",))
contradicted=L.append(Observation("neg","neg","neg","verifier","A","p","B",polarity="refutes"))
def status(l):
    A=induce_relations(l);d=A.find(D)
    return {"available":bool(d),"lineage":list(d.dependencies) if d else [],"truncated":A.truncated}
results={k:status(v) for k,v in {"valid":U,"withdrawn_old_support":new,"fresh_proof":fresh,"withdraw_fresh_use":fresh.withdraw("fresh"),"unbound":unbound,"unrelated_dependency":wrong,"refuted_base":contradicted}.items()}
assert results["valid"]["available"] and "first" in results["valid"]["lineage"]
assert results["fresh_proof"]["available"] and "fresh" in results["fresh_proof"]["lineage"] and "first" not in results["fresh_proof"]["lineage"]
assert all(not results[x]["available"] for x in ("withdrawn_old_support","withdraw_fresh_use","unbound","unrelated_dependency","refuted_base"))
Path(sys.argv[1]).write_text(json.dumps(results,indent=2))
print(json.dumps(results,indent=2))
