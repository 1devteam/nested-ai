"""Replay actual Nested routes/work/ILE on PostgreSQL + real JetStream."""
from . import __init__
from simulations.scale02 import scope  # fixture-only config before host imports
import argparse, asyncio, json, os, sys, traceback, threading, time
from pathlib import Path
from unittest.mock import patch
from sqlalchemy import create_engine,text
from sqlalchemy.ext.asyncio import create_async_engine
import psycopg2
from backend.core.execution.postgres_repository import PostgresRepository
from backend.core.execution.repository import empty
from backend.core.execution.identity import fingerprint,identity
from backend.core.event_bus.nats_bus import NATSEventBus
from backend.core.execution.delivery import ExecutionDelivery
from backend.economy.treasury.paper import PaperTreasury
from backend.ile_engine.sql_store import SQLAlchemyObservationStore
from backend.agents.tools.tool_registry import WebSearchTool
from simulations.scale02.run import World,scenario,T,B,U,V,M
from .service import Services

class PostgresWorld(World):
    def __init__(self,path,services,reopen=False):
        self.services=services
        self.delivery=None
        self.bus=None
        super().__init__(path,"event",reopen=reopen)

    def build_engines(self,path,reopen):
        file=path/"database-name.txt"
        if reopen:self.database=file.read_text()
        else:
            self.database="tgse_"+fingerprint(str(path))[:24]
            self.services.create_db(self.database)
            file.write_text(self.database)
        dsn=self.services.postgres(self.database,"tgse_runtime")
        return create_engine(dsn,pool_pre_ping=True),create_async_engine(dsn.replace("postgresql://","postgresql+asyncpg://",1),pool_pre_ping=True)

    def create_repository(self,now):
        return PostgresRepository(self.sync,self.provider,(T,B),now)

    def restart(self,now):
        super().restart(now)
        if self.delivery:
            self.delivery.repo=self.repo
            self.delivery.application=self.rt

    async def transport(self):
        if self.delivery is None:
            self.bus=NATSEventBus(self.services.url,connect_budget=2,max_reconnect_attempts=1)
            await self.bus.connect()
            self.delivery=ExecutionDelivery(self.repo,self.rt,self.bus,self.database)
            await self.delivery.connect()
        return self.delivery

    async def drain(self):
        d=await self.transport()
        return await d.tick()

    async def close(self):
        if self.bus:
            await self.bus.disconnect()
        await super().close()

    def readback(self):
        # Independent SQL observation using migration/diagnostic identity, not application repository.
        c=psycopg2.connect(self.services.postgres(self.database))
        try:
            with c.cursor() as cur:
                state=empty()
                cur.execute("SELECT bucket,id,body FROM execution_records ORDER BY bucket,id")
                for bucket,key,body in cur.fetchall():state[bucket][key]=body
                cur.execute("SELECT tenant,event_id,stream,sequence FROM execution_delivery_acks ORDER BY tenant,event_id")
                acks=cur.fetchall()
                cur.execute("SELECT tenant_id,origin,count(*) FROM ile_observation_records GROUP BY tenant_id,origin ORDER BY tenant_id,origin")
                learning=cur.fetchall()
                cur.execute("SELECT tenant_id,identity FROM ile_observation_withdrawals ORDER BY tenant_id,identity")
                withdrawals=cur.fetchall()
                cur.execute("SELECT count(*) FROM execution_records WHERE bucket='events'")
                events=cur.fetchone()[0]
                cur.execute("SELECT version_num FROM alembic_version");rev=cur.fetchone()[0]
                cur.execute("SELECT count(*) FROM execution_records r LEFT JOIN execution_delivery_acks a ON a.tenant=r.tenant AND a.event_id=r.id WHERE r.bucket='events' AND a.event_id IS NULL")
                pending=cur.fetchone()[0]
        finally:c.close()
        return state,{"acks":acks,"learning":learning,"withdrawals":withdrawals,"events":events,"pending":pending,"revision":rev,
                       "broker_observations":self.delivery.observed if self.delivery else []}

async def extras(w,i):
    C=w.check
    if i==45:
        # No committed event for aborted canonical transaction.
        before=w.repo.snapshot()
        result=await w.submit(token="real")
        C("admission durable",w.count(),1)
        old=w.repo.snapshot()
        value=w.repo.transact(lambda d:d["events"].clear() or True,True,scope=("paper",T))
        C("rollback",value,None);C("rollback unchanged",w.repo.snapshot(),old)
        d=await w.transport()
        C("lost publication acknowledgement",await d.publish_pending(stop_after_broker=True),0)
        C("unrecorded publication",w.repo.publication_inventory(T),[])
        C("republish committed event",await d.publish_pending(),1)
        C("dedup actual JetStream",d.observed[-1]["duplicate"],True)
        C("one acknowledged event",len(w.repo.publication_inventory(T)),1)
        await d.consume()
        await w.completed(result["id"])
        C("one underlying search",len(w.calls),1)
    elif i==46:
        a=await w.submit()
        d=await w.transport()
        await d.publish_pending()
        await d.consume(leave_unacked=True)
        await w.completed(a["id"])
        # A synthetic forged foreign event cannot cause a second effect.
        await d.bus.publish_execution_hint(d.stream,d.subject,identity("foreign","event"))
        await d.consume()
        await d.recover()
        C("no duplicate effect",len(w.calls),1)
        C("one use",w.cash(),49975)
    elif i==47:
        a=await w.submit()
        d=await w.transport()
        await d.bus.disconnect()
        try:await d.publish_pending()
        except ConnectionError:C("strict no broker fallback",True,True)
        else:C("strict no broker fallback",False,True)
        C("no publication ack",w.repo.publication_inventory(T),[])
        await d.recover()
        await w.completed(a["id"])
        C("scan only one effect",len(w.calls),1)
        w.delivery=None;w.bus=None
        await w.drain()
        C("reconnected observer no repeat",len(w.calls),1)
    elif i==48:
        await w.submit(user=U,token="a")
        await w.submit(user=V,token="b")
        with w.sync.begin() as conn:
            C("unscoped RLS denies",conn.execute(text("SELECT count(*) FROM execution_records")).scalar_one(),0)
            w.repo.scoped(conn,T)
            C("tenant RLS isolates",conn.execute(text("SELECT count(*) FROM execution_records WHERE tenant=:t"),{"t":B}).scalar_one(),0)
            role=conn.execute(text("SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user")).one()
            C("runtime non-superuser no bypass",list(role),[False,False])
        try:
            with w.sync.begin() as conn:
                w.repo.scoped(conn,T)
                conn.execute(text("INSERT INTO execution_records(tenant,bucket,id,body) VALUES (:t,'keys','foreign','{}')"),{"t":B})
        except Exception:C("RLS cross-tenant write denied",True,True)
        else:C("RLS cross-tenant write denied",False,True)
        try:
            with w.sync.begin() as conn:
                w.repo.scoped(conn,T)
                conn.execute(text("UPDATE execution_records SET body='{}' WHERE bucket='events'"))
        except Exception:C("immutable event update rejected",True,True)
        else:C("immutable event update rejected",False,True)
        await w.drain()
        C("tenant a settled",w.cash(T),49975);C("tenant b settled",w.cash(B),49975)
    elif i==49:
        # Competing actual PostgreSQL connections, one command generation wins.
        a=await w.submit()
        key=w.key(a["id"])
        claims=await asyncio.gather(*[asyncio.to_thread(w.rt.life.claim,key,T,f"worker-{n}") for n in range(12)])
        C("single claim across 12 PostgreSQL transactions",sum(x is not None for x in claims),1)
        winner=next(n for n,x in enumerate(claims) if x is not None)
        row=w.repo.tenant_snapshot(T)["commands"][key]
        await w.rt.work(key,row,f"worker-{winner}",claims[winner])
        await w.completed(a["id"])
        C("single charge",w.cash(),49975)
    elif i==50:
        # 32 commands through actual host ingress, real PostgreSQL ILE store and independent provider.
        async def batch(user,prefix):
            return [await w.submit(user=user,token=prefix+str(n)) for n in range(16)]
        first,second=await asyncio.gather(batch(U,"a"),batch(V,"b"))
        d=await w.transport();await d.publish_pending()
        ids=[key for tenant in (T,B) for key in w.repo.tenant_snapshot(tenant)["events"]]
        # Each worker claims only its assigned event hints; duplicate delivery is harmless.
        tasks=[w.rt.drain(worker=f"worker-{n}",mode="event",deliveries=ids[n::4]) for n in range(4)]
        await asyncio.gather(*tasks)
        await d.consume()
        await d.recover()
        for user,rows,tenant in ((U,first,T),(V,second,B)):
            for r in rows:await w.completed(r["id"],user)
            C("paper settled",w.cash(tenant),49600)
            C("no reserve",w.reserved(tenant),0)
            ledger=await SQLAlchemyObservationStore(w.sessions,tenant).snapshot()
            C("retained independent learning",len([r for r in ledger.observations if r.origin=="independent-fixture-delivery"]),16)
        C("exact independent calls",len(w.calls),32)
    elif i==51:
        # Prove the exact FK lock relationship that was invisible in SQLite.
        def insert():
            with w.sync.connect() as conn:
                tx=conn.begin()
                try:
                    w.repo.scoped(conn,T)
                    conn.exec_driver_sql("SET LOCAL lock_timeout='250ms'")
                    conn.execute(text("INSERT INTO execution_records(tenant,bucket,id,body) VALUES (:t,'keys','lock-witness','{}')"),{"t":T})
                    return "compatible"
                except Exception as exc:
                    return getattr(getattr(exc,"orig",None),"pgcode",None)
                finally:tx.rollback()
        with w.sync.begin() as conn:
            conn.execute(text("SELECT id FROM tenants WHERE id=:t FOR UPDATE"),{"t":T})
            C("original exclusive lock blocks FK KEY SHARE",await asyncio.to_thread(insert),"55P03")
        with w.sync.begin() as conn:
            conn.execute(text("SELECT id FROM tenants WHERE id=:t FOR NO KEY UPDATE"),{"t":T})
            C("no-key lock permits canonical FK insert",await asyncio.to_thread(insert),"compatible")
            def writer():
                with w.sync.connect() as other:
                    tx=other.begin()
                    try:
                        other.exec_driver_sql("SET LOCAL lock_timeout='250ms'")
                        other.execute(text("SELECT id FROM tenants WHERE id=:t FOR NO KEY UPDATE"),{"t":T})
                        return "bad"
                    except Exception as exc:return getattr(getattr(exc,"orig",None),"pgcode",None)
                    finally:tx.rollback()
            C("no-key lock still serializes ILE writers",await asyncio.to_thread(writer),"55P03")
        C("no fabricated execution record",w.repo.tenant_snapshot(T)["keys"],{})
    else:raise ValueError(i)

async def run(out,services,selected,prior):
    out.mkdir(parents=True,exist_ok=False)
    retained=json.loads((prior/"summary.json").read_text()) if prior else []
    prior_by={r["case"]:r["state_digest"] for r in retained}
    results=[]
    for i in selected:
        path=out/f"H{i:02d}"
        w=None
        error=None
        try:
            w=PostgresWorld(path,services)
            async def search(tool,query,max_results=5):return await w.search(tool,query,max_results)
            with patch.object(WebSearchTool,"execute",search):
                await (scenario(w,i) if i<=44 else extras(w,i))
            state,readback=w.readback()
            w.check("independent SQL readback equals repository",fingerprint(state),fingerprint(w.repo.snapshot()))
            if i in prior_by:w.check("retained canonical state",fingerprint(state),prior_by[i])
        except BaseException:
            error=traceback.format_exc()
            print(error[-3000:],flush=True)
            if w:
                try:state,readback=w.readback()
                except Exception:state,readback={},{}
            else:state,readback={},{}
        if not path.exists():path.mkdir()
        receipt={"case":i,"status":"FAIL" if error else "PASS","error":error,
                 "checks":w.checks if w else [],"http":w.http if w else [],"provider_searches":w.calls if w else [],
                 "state_digest":fingerprint(state),"readback":readback}
        (path/"receipt.json").write_text(json.dumps(receipt,indent=2))
        (path/"state.json").write_text(json.dumps(state,indent=2))
        results.append({"case":i,"status":receipt["status"],"checks":len(receipt["checks"]),"state_digest":receipt["state_digest"],"error":error})
        if w:
            try:
                await w.close()
                services.dump(w.database,path/"database-readback.sql")
            except Exception:print(traceback.format_exc(),flush=True)
        print(f"H{i:02d} {receipt['status']} {len(receipt['checks'])}",flush=True)
    (out/"summary.json").write_text(json.dumps(results,indent=2))
    return int(any(r["status"]!="PASS" for r in results))

def main():
    p=argparse.ArgumentParser()
    for n in ("out","services","pgbin","pgshare","natsbin","library-path","prior"):p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--cases",type=int,nargs="+",default=list(range(1,52)))
    p.add_argument("--prune-services",action="store_true")
    a=p.parse_args()
    services=Services(a.services,a.pgbin,a.pgshare,a.natsbin,a.library_path)
    try:
        services.start()
        stop = threading.Event()
        def inspect_waits():
            log=services.root/"lock-waits.jsonl"
            while not stop.wait(1):
                try:
                    with psycopg2.connect(services.postgres(),connect_timeout=2) as c:
                        with c.cursor() as cur:
                            cur.execute("SELECT pid, datname, wait_event_type, wait_event, pg_blocking_pids(pid), left(query,240) FROM pg_stat_activity WHERE wait_event_type='Lock'")
                            rows=cur.fetchall()
                    if rows:
                        with log.open("a") as f:f.write(json.dumps({"time":time.time(),"waits":rows})+"\n")
                except Exception: pass
        monitor=threading.Thread(target=inspect_waits,daemon=True);monitor.start()
        try:return asyncio.run(run(a.out,services,a.cases,a.prior))
        finally:stop.set();monitor.join(timeout=3)
    finally:
        services.close()
        if a.out.exists(): services.preserve_logs(a.out/"service",a.prune_services)
if __name__=="__main__":raise SystemExit(main())
