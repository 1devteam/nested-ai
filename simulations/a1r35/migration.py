"""Upgrade an existing R34 archive, verify old bytes and withdrawal unchanged."""
from pathlib import Path
import argparse, json, os, subprocess
import psycopg2
from psycopg2.extras import Json
from sqlalchemy import create_engine
from backend.ile_engine.ile.frames import source_frame
from backend.ile_engine.ile import Observation,Relation
from backend.ile_engine.memory_index import selected_induction,Scope
from backend.ile_engine.sql_store import committed_evidence
from simulations.scale04.service import Services

def main():
    p=argparse.ArgumentParser()
    for n in ("services","pgbin","pgshare","natsbin","library-path","out"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    a.out.mkdir(parents=True)
    svc=Services(a.services,a.pgbin,a.pgshare,a.natsbin,a.library_path)
    checks=[]
    def check(name,actual,expected):
        checks.append(dict(name=name,actual=actual,expected=expected,pass_=actual==expected))
        assert actual==expected,(name,actual,expected)
    def migrate(action,revision):
        with (a.out/"migration-steps.log").open("ab") as f:
            subprocess.run([os.sys.executable,"-m","alembic",action,revision],env=svc.env|{"DATABASE_URL":svc.postgres("upgrade_witness"),"NATS_ENABLED":"false","OTEL_ENABLED":"false"},stdout=f,stderr=subprocess.STDOUT,check=True)
    def raw():
        with psycopg2.connect(svc.postgres("upgrade_witness")) as c,c.cursor() as q:
            q.execute("SELECT id,tenant_id,identity,event,evidence_group,origin,payload::text FROM ile_observation_records ORDER BY id")
            obs=q.fetchall()
            q.execute("SELECT id,tenant_id,identity FROM ile_observation_withdrawals ORDER BY id")
            return obs,q.fetchall()
    try:
        svc.start();svc.create_db("upgrade_witness")
        migrate("downgrade","f26a1a020001")
        fixture=source_frame("archived-source","event","group",("old-receipt",),{"name":"fixture HVAC","city":"Austin"},None,None,"fixture-receipt")
        plain=Observation("plain","old","old","fixture","A","p","B",polarity="supports")
        with psycopg2.connect(svc.postgres("upgrade_witness")) as c,c.cursor() as q:
            q.execute("INSERT INTO tenants(id,name,slug,settings,created_at,is_active) VALUES('test-a','A','a','{}',now(),true),('test-b','B','b','{}',now(),true)")
            for tenant,row in (("test-a",fixture),("test-a",plain),("test-b",plain)):
                q.execute("INSERT INTO ile_observation_records(tenant_id,identity,event,evidence_group,origin,payload) VALUES(%s,%s,%s,%s,%s,%s)",(tenant,row.identity,row.event,row.evidence_group,row.origin,Json(row.as_dict())))
            q.execute("INSERT INTO ile_observation_withdrawals(tenant_id,identity) VALUES('test-a','archived-source')")
        before=raw()
        migrate("upgrade","head")
        check("raw evidence and correction byte-identical",raw(),before)
        with psycopg2.connect(svc.postgres("upgrade_witness")) as c,c.cursor() as q:
            q.execute("SELECT count(*) FROM ile_observation_index")
            check("backfilled every old source including second tenant",q.fetchone()[0],3)
            q.execute("SELECT structure FROM ile_observation_index WHERE tenant_id='test-a' AND identity='archived-source'")
            meta=q.fetchone()[0]
            check("compact index retains role names not duplicate projected rows",meta["roles"],["city","name"])
            check("old fact keys indexed",len(meta["role_keys"]),2)
            q.execute("GRANT SELECT,INSERT ON ile_observation_index TO tgse_runtime")
        e=create_engine(svc.postgres("upgrade_witness","tgse_runtime"))
        rel=Relation("A",("p",),"B")
        withdrawn=Relation("archived-source",("source-record:has:name",),"archived-source:value:name")
        with e.connect().execution_options(isolation_level="REPEATABLE READ") as conn,conn.begin():
            p=committed_evidence(conn,"test-a",focuses=(rel,))
            check("existing ordinary fact reconstructed",selected_induction(p,rel).find(rel) is not None,True)
            check("only exact old ordinary payload decoded",p.decoded,1)
            p=committed_evidence(conn,"test-a",focuses=(withdrawn,))
            check("already withdrawn old source cannot prove claim",selected_induction(p,withdrawn).find(withdrawn) is None,True)
            check("selected old correction is complete",p.incomplete,False)
            p=committed_evidence(conn,"test-b",focuses=(withdrawn,))
            check("foreign source not fetched",p.decoded,0)
            old=committed_evidence(conn,"test-a",scopes=(Scope(role_pairs=(("name","fixture HVAC"),)),))
            check("original fact discoverable without ID after migration",[o.identity for o in old.observations],["archived-source"])
            check("original withdrawal visible after content lookup",list(old.withdrawn),["archived-source"])
        e.dispose()
        migrate("downgrade","f26a1a020001")
        check("rollback preserves original history",raw(),before)
        migrate("upgrade","head")
        check("reupgrade preserves original history",raw(),before)
        (a.out/"receipt.json").write_text(json.dumps({"status":"PASS","checks":checks},indent=2,default=str))
        print("MIGRATION PASS",len(checks),flush=True)
    finally:
        svc.close()
if __name__=="__main__":main()
