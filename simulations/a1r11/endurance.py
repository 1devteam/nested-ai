"""Deterministic dense/sparse component retention controls, synthetic only."""
from ile import Observation, ObservationLedger, Relation, induce_relations
import sys,json,time
from pathlib import Path
from statistics import median

def r(i,s,p,o,group,polarity="supports",**kw):
    return Observation(str(i),group,group,"observer-"+p,s,p,o,context=(group,),polarity=polarity,**kw)

def make(n,d):
    L=ObservationLedger()
    # Independent small connected clusters rather than a purely neutral ledger
    # (and stress a dense single hub separately).
    for i in range(n):
        g=f"g{i//2}"
        if d=="hub":
            s,o=(f"x{i}","hub") if i%2==0 else ("hub",f"x{i}")
        else:
            s,o=(f"x{i//2}",f"mid{i//2}") if i%2==0 else (f"mid{i//2}",f"y{i//2}")
        L=L.append(r(i,s,"left" if i%2==0 else "right",o,g))
    return L
rows=[]
for topology,counts in (("disjoint",(100,500,1000,1300,2000)),("hub",(20,50,100,200,500))):
    for n in counts:
        L=make(n,topology);raw=L.encode();elapsed=[];reload=[]
        for _ in range(3):
            t=time.perf_counter();P=ObservationLedger.replay(raw);reload.append((time.perf_counter()-t)*1e3)
            t=time.perf_counter();A=induce_relations(P);elapsed.append((time.perf_counter()-t)*1e3)
        rows.append({"topology":topology,"observations":n,"bytes":len(raw),"hypotheses":len(A.hypotheses),"truncated":A.truncated,"work":A.work_used,"replay_ms":round(median(reload),2),"induction_ms":round(median(elapsed),2)})
# Distinct paired examples establish a label, one pair is not enough.
L=ObservationLedger()
for i in range(3):
    g=f"lesson-{i}"
    L=L.append_frame((r(f"a{i}",f"a{i}","describes",f"b{i}",g),r(f"b{i}",f"b{i}","relates",f"c{i}",g),r(f"c{i}",f"a{i}","concerns",f"c{i}",g)))
L=L.append_frame((r("new1","new","describes","bridge","heldout"),r("new2","bridge","relates","target","heldout")))
held=Relation("new",("concerns",),"target")
A=induce_relations(L);assert A.find(held)
conflict=L.append_frame((r("bad1","bad","describes","badmid","conflict"),r("bad2","badmid","relates","badend","conflict"),r("bad3","bad","unrelated","badend","conflict")))
B=induce_relations(conflict);assert not B.find(held)
C=induce_relations(conflict.withdraw("bad3"));assert C.find(held)
rules={"heldout":bool(A.find(held)),"rule_count":len(A.rules),"conflicting_label":bool(B.find(held)),"withdraw_conflicting_label":bool(C.find(held))}
print(json.dumps({"scale":rows,"rule_correction":rules},indent=2))
Path(sys.argv[1]).write_text(json.dumps({"scale":rows,"rule_correction":rules},indent=2))
