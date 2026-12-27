"""Real Austin public HTTPS read through ordinary model-disabled Nested.
Independent witness uses its own HTTPS client, not the application's adapter.
All receipts/economics remain paper. No external writes or contacts.
"""
import asyncio,json,os,socket,ssl,secrets,sys
from datetime import datetime,timezone,timedelta
from pathlib import Path
from unittest.mock import patch
import httpx
from simulations.a1r7.run import World as R7World
from simulations.a1r7 import run as prior
from simulations.scale04 import run as base
from simulations.scale02.run import T,U,V,F,M,S
from backend.database.models import Tenant
from backend.database.session import SessionLocal
from backend.core.execution.identity import fingerprint

SOURCE="https://data.austintexas.gov/resource/3syk-w9eu.json"
MODE="austin_issued_permits"
class World(R7World):
    def __init__(self,path,services,reopen=False):
        super().__init__(path,services,reopen)
        self.public_case=int(path.name[1:])>=267
        self.proxy=os.environ.get("HTTPS_PROXY","")
        if self.public_case and not reopen:self.delegate_public(True)
    def delegate_public(self,allowed,mode=MODE):
        with SessionLocal() as db:
            org=db.get(Tenant,T)
            cfg=dict(org.settings["fixture_governance"])
            cfg["paper_research_source"]=mode
            ops=set(cfg["operations"])
            if allowed:ops.add("public_source_read")
            else:ops.discard("public_source_read")
            cfg["operations"]=sorted(ops)
            org.settings={**org.settings,"fixture_governance":cfg};db.commit()
    async def start_api(self):
        if self.public_case:
            self.api_env.update(PAPER_RESEARCH_SOURCE=MODE,PAPER_PUBLIC_SOURCE_PROXY=self.proxy)
        await super().start_api()
        if self.public_case:
            h=await self.req("GET","/health",user=None)
            self.check("actual public source selected",h["research_source"],MODE)
            self.check("paper remains distinct",h["real_income_verified"],False)
            self.check("public data mode",h["source_data_mode"],"actual_public_read_only")
    async def independent(self,records,assertions,label):
        raw=[]
        expected_fields="$select"
        async with httpx.AsyncClient(proxy=os.environ.get("HTTPS_PROXY") or None,
                trust_env=False,verify=ssl.create_default_context(),timeout=20,follow_redirects=False) as client:
            for record,assertion in zip(records,assertions):
                number=assertion["permit_number"];code=assertion["permit_type"]
                where=f"permit_number='{number}' AND permittype='{code}' AND upper(contractor_city)='AUSTIN'"
                if code=="MP":where+=" AND contractor_trade='Mechanical Contractor' AND upper(description) like '%HVAC%'"
                if code=="PP":where+=" AND contractor_trade='Plumbing Contractor'"
                params={"$select":"permit_number,permittype,contractor_trade,contractor_company_name,contractor_city,issue_date,work_class",
                        "$where":where,"$limit":2}
                r=await client.get(SOURCE,params=params)
                self.check(label+" external HTTPS status "+number,r.status_code,200)
                value=r.json()
                self.check(label+" exact provider identity "+number,len(value),1)
                x=value[0]
                self.check(label+" independently verified company "+number,x["contractor_company_name"].strip(),record["name"])
                self.check(label+" independently verified city "+number,x["contractor_city"],assertion["contractor_city"])
                self.check(label+" independently verified trade "+number,x["contractor_trade"],assertion["contractor_trade"])
                self.check(label+" independent issued date "+number,x["issue_date"][:10],assertion["issue_date"])
                self.check(label+" fixture inventory does not supply this record "+number,self.provider.record(T,record["id"]),None)
                raw.append({"url":str(r.url),"status":r.status_code,"provider_date":r.headers.get("date"),"body":value})
        self.record_result("independent-"+label,raw)
    async def learned(self,public):
        key=self.key(public)
        for _ in range(200):
            ledger=await self.ledger()
            rows=[x for x in ledger.ledger.observations if x.origin=="independent-public-source-delivery" and key in x.context]
            if rows:return rows
            await asyncio.sleep(.075)
        raise AssertionError("public evidence-specific learning absent")
    async def real_direct(self):
        await self.boot()
        goal="Please find 3 HVAC companies in Austin. Do not modify records or contact anyone."
        before=self.cash()
        status,r=await self.query(goal,"actual-hvac")
        self.check("actual source mission admitted",status,201)
        v=await self.terminal(r["id"])
        self.check("actual public completion",v["status"],"completed")
        a=v["result"]["artifacts"][0]
        self.check("actual source mode reported",a["source_mode"],MODE)
        self.check("no model",v["result"]["model_used"],False)
        self.check("actual count",len(a["records"]),3)
        self.check("company name distinct",len({x["name"].casefold() for x in a["records"]}),3)
        self.check("read-only",a["no_contact"],True)
        self.check("not exhaustive",a["source_exhaustive"],False)
        self.check("paper only",a["real_income_verified"],False)
        self.check("exact paper cost",self.cash(),before-25)
        self.check("independent source proof bound",a["source_assertions_digest"],fingerprint(a["source_assertions"]))
        self.check("observed-at timestamp retained",datetime.fromisoformat(a["source_observed_at"]).utcoffset()==timedelta(0),True)
        await self.independent(a["records"],a["source_assertions"],"hvac")
        rows=await self.learned(v["id"])
        self.check("actual source learning supported",rows[0].polarity,"supports")
        self.check("researcher capability qualified",await self.rt.observer.supports(T,"researcher","hvac companies"),True)
        h=await self.req("GET","/health",user=None)
        self.check("actual source HTTPS observed",h["public_source_last_read"]["status"],"observed")
        self.check("discovery and separate readbacks executed",h["public_source_last_read"]["discovery_requests"]==1 and h["public_source_last_read"]["readback_requests"]>=3,True)
        await self.stop_api();await self.start_api()
        status,replay=await self.query(goal,"actual-hvac")
        self.check("exact same mission replay",replay["id"],v["id"])
        self.check("exact terminal artifact after restart",await self.terminal(v["id"]),v)
        self.check("no repeated cost",self.cash(),before-25)
        self.check("historical verified public learning is not a fresh source request",(await self.req("GET","/health",user=None))["public_source_last_read"]["discovery_requests"],0)
        status,heldout=await self.query("Find two plumbers in Austin. No contact.","actual-heldout-plumbing")
        self.check("fresh model-free source scope after restart",status,201)
        other=await self.terminal(heldout["id"])
        self.check("actual held-out plumbing completed",other["status"],"completed")
        fresh=other["result"]["artifacts"][0]
        await self.independent(fresh["records"],fresh["source_assertions"],"heldout-plumbing")
        await self.learned(other["id"])
        self.check("old HVAC competence retained",await self.rt.observer.supports(T,"researcher","hvac companies"),True)
        self.check("new plumbing competence learned",await self.rt.observer.supports(T,"researcher","plumbing companies"),True)
        self.check("exact two fresh paper receipts",self.cash(),before-50)
        n=self.count();cash=self.cash()
        reads=(await self.req("GET","/health",user=None))["public_source_last_read"]["discovery_requests"]
        for label,request in (
            ("city","Find 2 HVAC companies in Dallas. Do not contact anyone."),
            ("category","Find 2 roofers in Austin. Do not contact anyone."),
            ("contact","Find 2 HVAC companies in Austin. Contact them."),
            ("publication","Find 2 HVAC companies in Austin. Do not contact anyone. Publish the results.")):
            status,_=await self.query(request,"unsupported-"+label)
            self.check("unsupported "+label,status,422)
        self.delegate_public(False)
        try:
            status,_=await self.query("Find 2 HVAC companies in Austin. Do not contact anyone.","authority-removed")
            self.check("revoked explicit source authority",status,403)
        finally:self.delegate_public(True)
        self.delegate_public(True,mode="fixture")
        try:
            status,_=await self.query("Find 2 HVAC companies in Austin. Do not contact anyone.","tenant-source-revoked")
            self.check("tenant source selection revoked independently of operation",status,403)
        finally:self.delegate_public(True)
        status,_=await self.observe_http("POST",M,{"objective":goal,"agent_id":"agent-"+T},"foreign-principal",user=V)
        self.check("foreign tenant not authorized",status,403)
        status,_=await self.observe_http("POST",S,{"name":"Commercial prohibited","agent_id":"agent-"+T,"trigger_type":"interval","interval_seconds":60,"max_runs":1,
                 "nominal_start":(datetime.now(timezone.utc)+timedelta(seconds=30)).isoformat(),"mission_payload":{"economic_cycle":{}}},"commercial-prohibited")
        self.check("economic schedule excluded in real read-only profile",status,403)
        self.check("unsupported and unauthorized requests made no discovery",(await self.req("GET","/health",user=None))["public_source_last_read"]["discovery_requests"],reads)
        self.check("no unsupported or unauthorized commands",self.count(),n)
        self.check("no unauthorized expense",self.cash(),cash)
        await self.no_model()
    async def real_report(self):
        await self.boot()
        goal="Find 2 HVAC companies in Austin and 2 plumbers in Austin. Do not contact anyone."
        wf=await self.workforce(["researcher","researcher","analyst","writer","reviewer"],"mixed")
        before=self.cash()
        status,r=await self.observe_http("POST",F+"/"+wf["id"]+"/run",{"goal":goal,"deliverable":"verified_report"},"actual-report")
        self.check("actual mixed workforce admission",status,202)
        await self.wait_until(lambda:not any(x["state"] in ("queued","executing") for x in self.repo.tenant_snapshot(T)["commands"].values()),timeout=120)
        v=await self.report_view(wf,r)
        self.check("actual report complete",v["status"],"completed")
        self.check("real source declared",v["research_source"],MODE)
        self.check("all five children accepted",v["all_accepted"],True)
        self.check("no model",v["model_used"],False)
        a=v["deliverable"]["report"]
        self.check("public report explicitly labels source","Verified public-source research report (paper execution)" in a["text"],True)
        self.check("no publication",a["published"],False)
        self.check("paper cost five children",self.cash(),before-125)
        for i,g in enumerate(a["groups"]):
            self.check("group count "+str(i),len(g["records"]),2)
            self.check("report observation time "+str(i),g["source_observed_at"] in a["text"],True)
            await self.independent(g["records"],g["source_assertions"],"group-"+str(i))
        self.check("IRE reviewer independently qualified",await self.wait_supported(T,"reviewer","artifact:review"),True)
        self.check("plumbing independently qualified",await self.wait_supported(T,"researcher","plumbing companies"),True)
        print("REPORT ACTUAL",v["run_id"],flush=True)
        self.record_result("public-report",a)
        self.check("no real income",(await self.enterprise_view())["real_income_verified"],False)
        await self.no_model()
    async def source_outage(self):
        # Actual non-listening proxy, no fabricated source response.
        with socket.socket() as blocker:
            blocker.bind(("127.0.0.1",0));working=self.proxy
            self.proxy=f"http://127.0.0.1:{blocker.getsockname()[1]}"
            await self.boot()
            goal="Find 2 HVAC contractors in Austin. Do not contact anyone."
            before=self.cash();status,r=await self.query(goal,"source-offline")
            self.check("authorized scoped command admitted",status,201)
            view=await self.terminal(r["id"])
            self.check("source outage fails without substitute",view["status"],"failed")
            self.check("no fabricated result",view["result"],None)
            self.check("no expense for inaccessible real source",self.cash(),before)
            self.check("source health reports unavailable",(await self.req("GET","/health",user=None))["public_source_last_read"]["status"],"unavailable")
            await self.stop_api()
            self.proxy=working
        await self.start_api()
        status,r=await self.query(goal,"source-new-attempt")
        self.check("authorized fresh attempt",status,201)
        v=await self.terminal(r["id"])
        self.check("actual restored read",v["status"],"completed")
        a=v["result"]["artifacts"][0]
        await self.independent(a["records"],a["source_assertions"],"recovered")
        self.check("only one actual paper expense",self.cash(),before-25)
        await self.no_model()

    async def negative_startup(self):
        self.delegate_public(True,mode="fixture")
        refused=False
        try:await self.boot()
        except AssertionError:
            refused=bool(self.api_process and self.api_process.poll() is not None)
        self.check("actual process refused incompatible tenant source",refused,True)
        await self.stop_api()
        self.check("startup did not create work",self.count(),0)
        self.check("startup did not charge paper capital",self.cash(),50000)
        self.delegate_public(True)
        await self.start_api()
        h=await self.req("GET","/health",user=None)
        self.check("explicit compatible tenant source starts",h["research_source"],MODE)
        self.check("no automatic public source read on startup",h["public_source_last_read"]["status"],"not_checked")
        self.check("still no command",self.count(),0)
        await self.no_model()

    async def fresh_public_install(self):
        from sqlalchemy import create_engine
        from backend.core.execution.postgres_repository import PostgresRepository
        await self.boot();await self.stop_api()
        fresh="fresh_"+fingerprint(str(self.path))[:24]
        self.services.create_db(fresh)
        dburl=self.services.postgres(fresh,"tgse_runtime")
        # Ordinary setup-only process on a genuinely newly migrated database.
        env=self.api_env|{"DATABASE_URL":dburl,"CANONICAL_RUNTIME_MODE":"disabled"}
        self.api_process=self.launch("setup-api",["-m","uvicorn","backend.main:app","--host","127.0.0.1","--port",str(self.api_port),"--no-access-log"],env)
        self.live_base=f"http://127.0.0.1:{self.api_port}"
        await self.wait_health(503)
        password="disposable-r8-paper-password!"
        user=await self.req("POST","/api/v1/auth/register",{"email":"public-paper@example.com","password":password,"name":"Public paper operator"},user=None,expected=201)
        tenant,uid=user["tenant_id"],user["id"]
        await self.stop_api()
        engine=create_engine(dburl);repo=PostgresRepository(engine,self.provider,[tenant])
        self.check("newly migrated tenant has no paper book",repo.tenant_snapshot(tenant)["books"],{})
        self.check("new tenant has no fixture inventory",self.provider.records(tenant),[])
        secret=secrets.token_urlsafe(40)
        for path in (self.client_creds,self.gateway_creds):
            path.write_text(json.dumps({tenant:secret}))
            path.chmod(0o600)
        env=self.api_env|{"DATABASE_URL":dburl,"CANONICAL_TENANTS":json.dumps([tenant]),"CANONICAL_BROKER_NAMESPACE":fresh}
        cmd=[sys.executable,"-m","scripts.provision_paper","--tenant",tenant,"--principal",uid,"--agent","paper-actor",
                "--confirm-paper-only","--research-source",MODE,"--confirm-public-read-only"]
        async def provision(args):
            proc=await asyncio.create_subprocess_exec(*args,env=env,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
            out,err=await proc.communicate()
            with (self.path/"provision.log").open("ab") as f:f.write(out+err)
            return proc.returncode,out
        code,_=await provision(cmd[:-1])
        self.check("missing explicit public-read-only confirmation refused",code!=0,True)
        code,out=await provision(cmd)
        self.check("actual existing operator command provisions public source without model",code,0)
        result=json.loads(out.decode().splitlines()[-1])
        self.check("real source delegation explicit",result["research_source"],MODE)
        self.check("operator model explicitly disabled",result["model_mode"],"disabled")
        code,out=await provision(cmd)
        self.check("exact provisioning replay",code,0)
        self.check("exact replay read-only",json.loads(out.decode().splitlines()[-1])["status"],"already-configured")
        self.check("one paper genesis",len(repo.tenant_snapshot(tenant)["journals"]),1)
        self.api_env=env;await self.start_api()
        login=await self.req("POST","/api/v1/auth/login",{"email":"public-paper@example.com","password":password},user=None)
        self.tokens[U]=login["access_token"]
        created=await self.req("POST",M,{"objective":"Find 2 HVAC companies in Austin. Do not contact anyone.","agent_id":"paper-actor"},token="fresh-public",expected=201)
        await self.wait_until(lambda:bool(repo.tenant_snapshot(tenant)["commands"]) and all(x["state"] in ("succeeded","failed","cancelled") for x in repo.tenant_snapshot(tenant)["commands"].values()),timeout=90)
        view=await self.req("GET",M+"/"+created["id"])
        self.check("fresh actual source mission completed",view["status"],"completed")
        self.check("fresh mission model disabled",view["result"]["model_used"],False)
        a=view["result"]["artifacts"][0]
        self.check("fresh actual verified source",a["source_mode"],MODE)
        await self.independent(a["records"],a["source_assertions"],"fresh-tenant")
        state=repo.tenant_snapshot(tenant)
        self.check("fresh paper expense exactly 25 cents",sum(j["postings"].get("expense",0) for j in state["journals"].values()),25)
        self.record_result("fresh-state",state)
        await self.no_model()
        await self.stop_api()
        self.services.dump(fresh,self.path/"fresh-database-readback.sql")
        engine.dispose()

async def extras(w,i):
    try:
        if i==267:await w.real_direct()
        elif i==268:await w.real_report()
        elif i==269:await w.source_outage()
        elif i==270:await w.negative_startup()
        elif i==271:await w.fresh_public_install()
        else:return await prior.extras(w,i)
    finally:
        if i>=267:await w.halt()
def main():
    with patch.object(base,"PostgresWorld",World),patch.object(base,"extras",extras):return base.main()
if __name__=="__main__":raise SystemExit(main())
