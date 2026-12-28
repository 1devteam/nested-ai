"""Exact embedded ILE qualification, synthetic observations, no host receipts."""
from ile import Observation, ObservationLedger, Relation, induce_relations
import json, time
from dataclasses import asdict
from pathlib import Path
import sys
R=Relation("researcher",("produces","matches"),"document")
D=Relation("researcher",("produces","matches","serves"),"brief")
UNRELATED=Relation("plumber",("known",),"trade")
def row(i,s,p,o,g,origin,**kwargs):
    return Observation(i,g,g,origin,s,p,o,context=(g,),polarity="supports",**kwargs)
def group(ledger,n):
    a=row(f"a{n}","researcher","produces","report",f"g{n}","delivery")
    b=row(f"b{n}","report","matches","document",f"g{n}","inventory",dependencies=(a.identity,))
    return ledger.append_frame((a,b))
def use(ledger,id="u",outcome="success",deps=("a1","b1","a2","b2")):
    return ledger.append(Observation(id,id,id,"independent-use","researcher",R.predicate,"document",context=(id,),dependencies=deps,kind="utilization",outcome=outcome))
def view(ledger):
    a=induce_relations(ledger); r=a.find(R); d=a.find(D)
    return {"two_edge":r is not None,"three_edge":d is not None,"groups":list(r.support.evidence_groups) if r else [],"uses":list(r.support.successful_utilization_groups) if r else [],"deep_dependencies":list(d.dependencies) if d else [],"unrelated":a.find(UNRELATED) is not None,"work":a.work_used,"truncated":a.truncated,"count":len(ledger.observations)}
base=ObservationLedger().append(row("c","document","serves","brief","context","source")).append(row("other","plumber","known","trade","other","other"))
one=group(base,1); two=group(one,2); used=use(two); failed=use(two,outcome="failure")
rows={}
def capture(name,ledger,expected):
    r=view(ledger); rows[name]=r
    assert all(r[k]==v for k,v in expected.items()),(name,r,expected)
capture("cold",base,{"two_edge":False,"three_edge":False})
capture("one_group",one,{"two_edge":True,"three_edge":False})
capture("two_groups_no_use",two,{"two_edge":True,"three_edge":False})
capture("failed_use",failed,{"three_edge":False,"uses":[]})
capture("successful_use",used,{"three_edge":True,"uses":["u"]})
capture("withdraw_use",used.withdraw("u"),{"three_edge":False,"unrelated":True})
capture("exact_replay",ObservationLedger.replay(used.encode()),{"three_edge":True})
# Remove every foundational fact, then independently reacquire the same relation.
removed=used
for i in ("a1","b1","a2","b2"):removed=removed.withdraw(i)
capture("foundation_removed",removed,{"two_edge":False,"three_edge":False})
fresh=group(group(removed,3),4)
capture("new_foundation_existing_use",fresh,{"two_edge":True})
# Duplicate same group and failed replacement cannot generate independent reinforcement.
same=one
for i in range(10):
    same=same.append(row("repeat"+str(i),"researcher","produces","report","g1","delivery"))
capture("duplicate_group",use(same,deps=("a1","b1")),{"three_edge":False})
capture("withdraw_one_of_two_groups",used.withdraw("a1").withdraw("b1"),{"three_edge":False,"unrelated":True})
capture("withdraw_unused_observation",used.withdraw("other"),{"three_edge":True,"unrelated":False})
# Is a successful-use row part of the returned hypothesis provenance?
rows["missing_use_from_deep_lineage"]={"observed":"u" not in view(used)["deep_dependencies"],"dependency_ids":view(used)["deep_dependencies"]}
print(json.dumps(rows,indent=2))
Path(sys.argv[1]).write_text(json.dumps(rows,indent=2))
