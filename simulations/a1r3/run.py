"""R3: current role capacity is a resource shared by native work paths."""
from simulations.a1r2 import run as prior
from simulations.scale04 import run as base
from simulations.scale02.run import T,U,GOAL,OTHER
from backend.database.models import Tenant
from backend.database.session import SessionLocal
from backend.agents.integration.governance_hooks import GovernanceHooks
from backend.core.execution.workforce import Workforce
from backend.core.execution.commercial_application import CommercialApplication
from unittest.mock import patch

class CapacityWorld(prior.StrategyWorld):
    def capacity(self,reviewer=1,commander=0,analyst=2):
        with SessionLocal() as db:
            GovernanceHooks.lock_authority(db,T)
            org=db.get(Tenant,T)
            cfg=dict(org.settings["fixture_governance"])
            cfg["workforce_role_capacity"]={"researcher":2,"analyst":analyst,"writer":2,"reviewer":reviewer,"commander":commander}
            org.settings={**org.settings,"fixture_governance":cfg};db.commit()
    def available(self):
        return Workforce.capacity_view(self.repo,self.repo.tenant_snapshot(T),T,U)["free"]

async def scenario(w,i):
    C=w.check
    if i==223:
        await w.train();w.capacity()
        a=await w.current_offer("lower",GOAL,1000);b=await w.current_offer("higher",OTHER,1500)
        j=await w.strategy_job(cap=2,total=800)
        w.seed(prior.slot(0),(a,GOAL),(b,OTHER));await w.hold_delivery();await w.fire(j)
        d=await w.decision(j);C("cash sufficient for both, physical role is exclusive",d["selection"]["capacity_cents"]>=800,True)
        C("global optimizer chooses greater contribution in feasible role bound",d["selected"],[b.identity])
        C("one reviewer reservation",d["selection"]["role_reservations"]["reviewer"],1)
        C("actual outstanding canonical plan consumes reviewer",w.available()["reviewer"],0)
        await w.finish_members(j);await w.settle(b)
        C("terminal root releases noncash capacity",w.available()["reviewer"],1)
        w.seed(prior.slot(1),(a,GOAL));await w.paid_slot(j,a,1)
        C("two independently settled customers",(await w.enterprise_view())["paper"]["tenant_recognized_revenue_cents"],2500)
    elif i==224:
        await w.train();w.capacity();await w.hold_delivery()
        a,_=await w.offer(identity_="direct-one",train=False,seed=False)
        b,_=await w.offer(identity_="direct-two",train=False,seed=False)
        f,r=await w.report(single=True,token="direct-first",wf={"id":a.workforce_id})
        C("direct reservation in canonical plan",w.available()["reviewer"],0)
        await w.report(single=True,token="direct-second",wf={"id":b.workforce_id},expected=409)
        C("second direct parent cannot oversubscribe",w.available()["reviewer"],0)
        w.capacity(0)
        w.wake.set();await w.drain()
        C("direct terminal releases capacity",(await w.report_view(f,r))["status"],"completed")
        C("reduction remains in effect after existing commitment settles",w.available()["reviewer"],0)
        w.capacity()
        C("explicit restoration makes role available",w.available()["reviewer"],1)
        a=await w.current_offer("drift");j=await w.strategy_job(cap=1)
        w.seed(prior.slot(0),(a,prior.NOVEL));await w.hold_delivery()
        original=CommercialApplication.admit
        async def reduce(owner,*args,**kw):
            result=await original(owner,*args,**kw)
            if kw.get("prepare_only"):w.capacity(0)
            return result
        with patch.object(CommercialApplication,"admit",reduce):await w.fire(j,expected=409)
        C("stale capacity does not produce root",len(w.root_rows()),0)
        C("stale capacity does not consume nominal slot",len((await w.history(j))["occurrences"]),0)
        w.capacity();await w.paid_slot(j,a)
    elif i==225:
        w.cycle_mode=True;await w.boot();w.capacity(0)
        a=await w.signal("cold-role");j=await w.auto_trial_job(cap=3,total=1200)
        w.signal_market(0,a);await w.hold_delivery();await w.fire(j)
        C("unavailable role prevents internal investment",(await w.history(j))["occurrences"][0]["status"],"no_action")
        C("no fabricated qualification",await w.rt.observer.supports(T,"reviewer","artifact:review"),False)
        C("no unqualified acquisition",len(w.acquisitions()),0)
        w.capacity();w.signal_market(1,a);await w.hold_delivery();await w.fire(j,1);await w.finish_members(j,1)
        C("capacity restoration enables actual cold qualification",await w.rt.observer.supports(T,"reviewer","artifact:review"),True)
        w.signal_market(2,a);await w.hold_delivery();await w.fire(j,2);await w.settle_chosen(j,2)
        C("one actual acquisition pair after qualification",len(w.acquisitions()),2)
    elif i==226:
        await w.train();w.capacity(0)
        a=await w.signal("impossible-now");j=await w.acquisition_job(cap=2,total=800)
        w.signal_market(0,a);await w.hold_delivery();await w.fire(j)
        C("qualified but no capacity: no acquisition cost",len(w.acquisitions()),0)
        C("qualified but unavailable is not chosen",(await w.history(j))["occurrences"][0]["status"],"no_action")
        w.capacity();w.signal_market(1,a)
        original=CommercialApplication.admit
        async def unrelated(owner,*args,**kw):
            result=await original(owner,*args,**kw)
            if kw.get("prepare_only"):w.capacity(1,commander=3)
            return result
        with patch.object(CommercialApplication,"admit",unrelated):await w.fire(j,1)
        await w.settle_chosen(j,1)
        C("irrelevant unused commander capacity didn't invalidate report",len(w.root_rows()),1)
    elif i==227:
        from simulations.scale08.run import USER
        await w.train();w.capacity(analyst=1);await w.hold_delivery()
        a,_=await w.offer(identity_="cross-lane",train=False,seed=False)
        f,r=await w.report(single=True,token="one-analyst",wf={"id":a.workforce_id})
        C("workforce reserves shared analyst",w.available()["analyst"],0)
        await w.finance_statement(expected=409)
        w.wake.set();await w.drain()
        C("released actual report",(await w.report_view(f,r))["status"],"completed")
        statement=await w.finance_statement()
        C("same actual analyst direct lane now available",statement["success"],True)
        await w.hold_delivery()
        pending=await w.rt.submit_specialized(USER,"pending-analyst","analyst",{"analysis_type":"enterprise_financial"})
        C("direct pending command claims actual analyst role",w.available()["analyst"],0)
        a=await w.current_offer("commercial-capacity")
        j=await w.strategy_job(cap=2,total=800)
        w.seed(prior.slot(0),(a,prior.NOVEL));await w.fire(j)
        C("commercial report shares direct analytical capacity",(await w.history(j))["occurrences"][0]["status"],"no_action")
        C("resource shortfall specific to analyst",(await w.decision(j))["resource_gap"]["role_units"],{"analyst":1})
        await w.rt.drain_one(pending,T,"direct-capacity-witness")
        C("direct terminal releases shared analyst",w.available()["analyst"],1)
        w.seed(prior.slot(1),(a,prior.NOVEL));await w.paid_slot(j,a,1)
    elif i==228:
        await w.train();w.capacity()
        a=await w.current_offer("first-low",GOAL,1000);b=await w.current_offer("first-high",OTHER,1500)
        j=await w.strategy_job(cap=2,total=1200)
        w.seed(prior.slot(0),(a,GOAL),(b,OTHER));await w.paid_slot(j,b)
        d=await w.decision(j);gap=d["resource_gap"]
        C("derive exact missing workforce role from economics",gap["role_units"],{"reviewer":1})
        C("conditional paper opportunity not actual income",gap["conditional_paper_net_delta_cents"],600)
        C("improvement proposal cannot change capacity",w.available()["reviewer"],1)
        C("proposal binds actual decision",gap["basis_digest"],d["source_state_digest"])
        w.capacity(2)
        c=await w.current_offer("second-high",OTHER,1300)
        w.seed(prior.slot(1),(a,GOAL),(c,OTHER));await w.hold_delivery();await w.fire(j,1)
        C("operator-expanded resource consumed in same allocation",set((await w.decision(j,1))["selected"])=={a.identity,c.identity},True)
        C("actual two role reservations",w.available()["reviewer"],0)
        await w.finish_members(j,1);await w.settle(a);await w.settle(c)
        C("all actual fixture customer settlements", (await w.enterprise_view())["paper"]["tenant_recognized_revenue_cents"],3800)
        C("both actual role reservations released",w.available()["reviewer"],2)
    elif i==229:
        await w.train();w.capacity()
        a=await w.current_offer("expensive-alt",GOAL,1000);b=await w.current_offer("higher-alt",OTHER,1500)
        j=await w.strategy_job(cap=1,total=400)
        w.seed(prior.slot(0),(a,GOAL),(b,OTHER));await w.paid_slot(j,b)
        d=await w.decision(j)
        C("financial ceiling, not role ceiling, binds selected work",d["selection"]["capacity_cents"],400)
        C("no false organizational improvement", "resource_gap" in d,False)
    elif i==230:
        await w.train();w.capacity()
        a=await w.current_offer("browser-low",GOAL,1000);b=await w.current_offer("browser-high",OTHER,1500)
        j=await w.strategy_job(cap=1,total=800)
        w.seed(prior.slot(0),(a,GOAL),(b,OTHER));await w.paid_slot(j,b)
        await verify_surfaces(w)
    elif i==231:
        await w.train();w.capacity()
        a=await w.current_offer("before-restore",GOAL,1000)
        j=await w.strategy_job(cap=2,total=800)
        w.seed(prior.slot(0),(a,GOAL));await w.paid_slot(j,a)
        await witness_restore(w,j,a)
    else:raise ValueError(i)

async def verify_surfaces(w):
    import asyncio,json,os,socket,sys,tempfile
    from pathlib import Path
    from starlette.applications import Starlette
    from starlette.routing import Route,Mount
    from starlette.responses import FileResponse
    from starlette.staticfiles import StaticFiles
    from playwright.async_api import async_playwright
    import uvicorn,httpx
    from simulations.scale02.run import V
    dist=Path("frontend/dist").resolve()
    if not (dist/"index.html").is_file():raise RuntimeError("actual frontend build required")
    async def page(request):return FileResponse(dist/"index.html")
    surface=Starlette(routes=[Route("/revenue",page),Mount("/assets",StaticFiles(directory=dist/"assets")),Mount("/",w.app)])
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen();port=sock.getsockname()[1]
    url=f"http://127.0.0.1:{port}"
    server=uvicorn.Server(uvicorn.Config(surface,lifespan="off",log_level="warning",access_log=False))
    job=asyncio.create_task(server.serve(sockets=[sock]))
    try:
        for _ in range(100):
            if server.started:break
            await asyncio.sleep(.02)
        assert server.started
        async with httpx.AsyncClient(base_url=url,trust_env=False) as c:
            result=await c.get("/api/v1/revenue/dashboard",headers={"Authorization":"Bearer "+w.tokens[U]})
            result.raise_for_status();dashboard=result.json()
        enterprise=dashboard["enterprise"]
        w.check("API top and nested finance are same projection",dashboard["paper"],enterprise["paper"])
        w.check("actual capacity projection reflects terminal release",enterprise["role_capacity"]["available"]["reviewer"],1)
        w.check("actual fixture earnings via HTTP",enterprise["paper"]["tenant_recognized_revenue_cents"],1500)
        async def cli(token):
            with tempfile.TemporaryDirectory(dir=w.path) as root:
                config=Path(root)/".omnipath";config.mkdir()
                (config/"config.json").write_text(json.dumps({"api_url":url,"token":token}))
                proc=await asyncio.create_subprocess_exec(sys.executable,"-m","cli.omnipath","enterprise",
                    stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE,
                    env={**os.environ,"HOME":root,"NO_PROXY":"127.0.0.1,localhost","no_proxy":"127.0.0.1,localhost"})
                out,err=await asyncio.wait_for(proc.communicate(),30)
                return proc.returncode,out.decode(),err.decode()
        status,output,err=await cli(w.tokens[U])
        (w.path/"cli-process.log").write_text(f"status={status}\n{err}")
        w.check("native CLI exit",status,0)
        w.check("CLI and actual HTTP enterprise projection",json.loads(output),enterprise)
        (w.path/"cli-enterprise.json").write_text(output)
        status,output,err=await cli("invalid-fixture-token")
        w.check("invalid CLI authentication fails closed",status,1)
        w.check("invalid CLI no financial data",output,"")
        async with async_playwright() as pw:
            browser=await pw.chromium.launch(executable_path=os.environ.get("TGSE_BROWSER","/usr/bin/chromium"),args=["--no-sandbox","--disable-dev-shm-usage"])
            async def open_page(token):
                ctx=await browser.new_context()
                await ctx.add_init_script("localStorage.setItem('omnipath_token',"+json.dumps(token)+");localStorage.setItem('omnipath-auth',JSON.stringify({state:{token:"+json.dumps(token)+",username:'fixture',isAuthenticated:true},version:0}));")
                p=await ctx.new_page()
                errors=[]
                p.on("pageerror",lambda e:errors.append(str(e)))
                async with p.expect_response(lambda r:"/api/v1/revenue/dashboard" in r.url) as info:
                    await p.goto(url+"/revenue",wait_until="domcontentloaded")
                resp=await info.value
                return ctx,p,resp,errors
            ctx,p,resp,errors=await open_page(w.tokens[U])
            w.check("browser actual authenticated GET",resp.status,200)
            w.check("browser data equals CLI", (await resp.json())["enterprise"],enterprise)
            await p.get_by_text("Fixture earnings: $15.00",exact=True).wait_for(timeout=15000)
            await p.get_by_text("Resource improvement proposal (not committed): reviewer: +1",exact=False).wait_for(timeout=15000)
            await p.get_by_text("Observed fixture workforce availability:",exact=False).wait_for(timeout=15000)
            w.check("browser rendered truthful fixture label",await p.get_by_text("Paper simulation • real income not verified.",exact=False).count(),1)
            await p.get_by_text("Fixture runtime",exact=True).wait_for(timeout=15000)
            w.check("UI does not fabricate administrative authority",await p.get_by_text("Owner · Admin",exact=True).count(),0)
            w.check("UI does not mislabel fixture production",await p.get_by_text("production",exact=True).count(),0)
            w.check("actual UI JavaScript exceptions",errors,[])
            (w.path/"browser-visible.txt").write_text(await p.locator("body").inner_text())
            await p.screenshot(path=w.path/"browser-screen.png",full_page=True)
            await ctx.close()
            ctx,p,resp,errors=await open_page(w.tokens[V])
            w.check("foreign tenant authentic GET",resp.status,200)
            w.check("foreign tenant no private economic history",(await resp.json())["enterprise"]["economic_schedules"],[])
            await p.get_by_text("No scoped economic schedules recorded.",exact=True).wait_for(timeout=15000)
            w.check("foreign page no private resource proposal",await p.get_by_text("Resource improvement proposal",exact=False).count(),0)
            await ctx.close()
            ctx,p,resp,errors=await open_page("invalid-fixture-token")
            w.check("invalid browser identity refused",resp.status,401)
            await p.get_by_role("alert").filter(has_text="Enterprise dashboard unavailable or unauthorized").wait_for(timeout=15000)
            w.check("invalid user not shown simulated zero income",await p.get_by_text("Fixture earnings:",exact=False).count(),0)
            await ctx.close();await browser.close()
    finally:
        server.should_exit=True
        await asyncio.wait_for(job,10)

async def witness_restore(w,j,a):
    import asyncio,json,sqlite3,subprocess
    from pathlib import Path
    from backend.core.execution.identity import fingerprint
    from backend.database import session as host
    from backend.database.models import Token
    from backend.api.routes import auth
    from backend.agents.tools.tool_registry import WebSearchTool
    # Quiescent backup of the actual fixture runtime and independent data source.
    await w.halt()
    before,readback=w.readback()
    service=w.services
    backup=w.path/"native-full-backup.dump"
    subprocess.run([str(service.pgbin/"pg_dump"),"--format=custom","--file",str(backup),"--dbname",service.postgres(w.database)],
                   env=service.env,check=True)
    restored_path=w.path/"restored"/"H231";restored_path.mkdir(parents=True)
    with sqlite3.connect(w.path/"provider.sqlite") as source,sqlite3.connect(restored_path/"provider.sqlite") as dest:
        source.backup(dest)
    database="restore_"+fingerprint(str(w.path))[:24]
    service.db_command("CREATE DATABASE "+database)
    (restored_path/"database-name.txt").write_text(database)
    subprocess.run([str(service.pgbin/"pg_restore"),"--exit-on-error","--dbname",service.postgres(database),str(backup)],env=service.env,check=True)
    r=CapacityWorld(restored_path,service,reopen=True)
    r.cycle_mode=True
    try:
        await r.boot(held=True)
        recovered,proof=r.readback()
        w.check("full separate PostgreSQL restore: exact canonical state",fingerprint(recovered),fingerprint(before))
        w.check("independent ILE observation inventory retained",proof["learning"],readback["learning"])
        w.check("independent ILE withdrawal inventory retained",proof["withdrawals"],readback["withdrawals"])
        w.check("actual reviewer qualification from restored evidence",await r.rt.observer.supports(T,"reviewer","artifact:review"),True)
        w.check("role availability from restored existing owners",r.available()["reviewer"],1)
        w.check("old customer independently verified on restored provider",(await r.contract(a))["recognized_revenue_cents"],1000)
        # Rotate actual restored scoped fixture user token without changing authority.
        with host.SessionLocal() as db:
            db.query(Token).filter_by(token=r.tokens[U]).one().revoked=True
            token,expiry=auth.create_access_token(U,T)
            db.add(Token(token=token,token_type="access",user_id=U,expires_at=expiry));db.commit()
        await r.req("GET","/api/v1/revenue/dashboard",expected=401)
        r.tokens[U]=token
        w.check("new token sees exact prior fixture paper income",(await r.enterprise_view())["paper"]["tenant_recognized_revenue_cents"],1000)
        # New independent demand arrives AFTER restore, not from backup.
        async def search(tool,query,max_results=5):return await r.search(tool,query,max_results)
        from backend.database.models import Lead
        with host.SessionLocal() as db:
            # Fixture deterministic customer UUID sequence must continue after
            # original fixture history; production UUID generation is unchanged.
            r._customer_sequence=db.query(Lead).filter_by(tenant_id=T).count()
        with patch.object(WebSearchTool,"execute",search):
            b=await r.current_offer("after-restore",OTHER,1200)
            r.seed(prior.slot(1),(b,OTHER));await r.paid_slot(j,b,1)
            w.check("restored native runtime new actual fixture earnings",(await r.enterprise_view())["paper"]["tenant_recognized_revenue_cents"],2200)
            cash=r.cash();await r.fire(j,1)
            w.check("replay after restore no duplicate economic effect",r.cash(),cash)
        await r.halt()
        state,independent=r.readback()
        (restored_path/"state.json").write_text(json.dumps(state,indent=2))
        (restored_path/"receipt.json").write_text(json.dumps({"checks":r.checks,"readback":independent,"http":r.http,"provider_searches":r.calls},indent=2))
        service.dump(r.database,restored_path/"database-readback.sql")
    finally:
        await r.close()
        host.SessionLocal.configure(bind=w.sync);host.AsyncSessionLocal=w.sessions
    w.check("original database untouched by restored operation",fingerprint(w.repo.snapshot()),fingerprint(before))

async def extras(w,i):
    if i<=222:return await prior.extras(w,i)
    try:await scenario(w,i)
    finally:await w.halt()

def main():
    with patch.object(base,"PostgresWorld",CapacityWorld),patch.object(base,"extras",extras):return base.main()

if __name__=="__main__":raise SystemExit(main())
