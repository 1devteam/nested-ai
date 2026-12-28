"""Actual focused proof under dense unrelated structure; exact same witness on R35 and correction."""
from simulations.scale02 import scope
from unittest.mock import patch
from simulations.scale04 import run as base
from simulations.a1r36.run import Work,row,frame,query
from backend.ile_engine.ile import Relation
from backend.ile_engine.memory_index import Scope
from simulations.scale02.run import T

class World(Work):
    async def density(self):
        await self.boot()
        runtime=self.rt.observer.runtime(T)
        async def add(rows):
            await runtime.observe(tuple(rows),scope=Scope(events=(rows[0].event,)))
        async def proof(r,expected,label):
            code,x,elapsed=await self.proof(r)
            self.record_result(label,{"code":code,"proof":x,"elapsed":elapsed})
            self.check(label+" HTTP",code,200)
            self.check(label+" truth",x["status"],expected)
            return x
        direct=Relation("independent:a",("confirms",),"independent:b")
        await add((row("direct","direct",direct.subject,"confirms",direct.object),))
        first=await proof(direct,"supported","independent-cold")
        # A dense component with no matching predicate. Its internal
        # reasoning remains bounded, but cannot affect the independent proof.
        N=12;g="unrelated-dense"
        dense=[row(f"{g}:{i}:{j}",g,f"{g}:node:{i}","unrelated_dense",f"{g}:node:{j}") for i in range(N) for j in range(N) if i!=j]
        await add(dense)
        second=await proof(direct,"supported","independent-dense-after")
        self.check("unrelated dense archive preserves exact proof",second["dependencies"],first["dependencies"])
        self.check("independent proof decodes only one source",second["decoded_records"],1)
        # The dense component itself remains computationally challenging.
        dense_rel=Relation(g+":node:0",("unrelated_dense",),g+":node:1")
        await proof(dense_rel,"indeterminate","relevant-dense-hold")
        f={"path":["requires","establishes"],"label":"verified_fulfilled"}
        # Same evidence group contains both a true small reviewed pattern and
        # unrelated dense structure. Selecting the whole group is not necessary.
        g="mixed"
        rows=frame(f,g,"training")
        noise=[row(f"{g}:noise:{i}:{j}",g,f"{g}:noise:node:{i}","unrelated_dense",f"{g}:noise:node:{j}") for i in range(N) for j in range(N) if i!=j]
        await add(list(rows)+noise)
        await add(frame(f,"separate","training"))
        await add(frame(f,"heldout","holdout"))
        inferred=await proof(query(f,"heldout"),"supported","mixed-group-actual")
        self.check("exact candidate and holdout lineage",set(inferred["dependencies"])=={r.identity for r in rows+frame(f,"separate","training")+frame(f,"heldout","holdout")},True)
        self.check("dense irrelevant group rows not fetched",inferred["decoded_records"],8)
        await add(frame(f,"opposing","conflict"))
        await proof(query(f,"heldout"),"unsupported","mixed-competing-label")
        await runtime.withdraw("opposing:c",scope=Scope(identities=("opposing:c",)))
        await self.stop_api();await self.start_api()
        restored=await proof(query(f,"heldout"),"supported","mixed-corrected-restart")
        self.check("exact restored proof",restored["dependencies"],inferred["dependencies"])
        await self.no_model()

async def extras(w,i):
    try:await w.density()
    finally:await w.halt()

def main():
    with patch.object(base,"PostgresWorld",World),patch.object(base,"extras",extras):
        return base.main()
if __name__=="__main__":raise SystemExit(main())
