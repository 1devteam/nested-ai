"""Host qualification consumes actual ILE result. Synthetic graph only."""
from backend.ile_engine.ile import Observation, ObservationLedger, Relation, induce_relations
from backend.observation.verified_outcome import VerifiedOutcomeObserver
import json,sys
from pathlib import Path
L=ObservationLedger().append_frame((
    Observation("ability","known","known","delivery","capability:researcher","produces","verified:research:roofing companies",polarity="supports"),
    Observation("definition","known","known","inventory","verified:research:roofing companies","matches","category:roofing companies",polarity="supports",dependencies=("ability",))))
rows=[]
for n in (0,20,50,80,90,100,500,2050):
    X=L
    for i in range(n):
        k=f"hub{i}"; g=f"g{i}"
        X=X.append(Observation(k,g,g,"source",f"x{i}" if i%2==0 else "hub","edge", "hub" if i%2==0 else f"x{i}",polarity="supports"))
    raw={"unrelated_observations":n,"total_rows":len(X.observations),"bytes":len(X.encode())}
    try:
        A=induce_relations(X)
        q=VerifiedOutcomeObserver.qualification_from(X,"researcher","roofing companies")
        raw|={"truncated":A.truncated,"hypotheses":len(A.hypotheses),"relation_present":bool(A.find(Relation("capability:researcher",("produces","matches"),"category:roofing companies"))),"qualification":q["mode"]}
    except ValueError as e:raw["error"]=str(e)
    rows.append(raw)
print(json.dumps(rows,indent=2))
Path(sys.argv[1]).write_text(json.dumps(rows,indent=2))
