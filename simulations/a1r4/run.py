"""Real configured backend.main:app subprocess, not injected test composition."""
import asyncio,json,os,socket,sys,subprocess,secrets,time
from pathlib import Path
import httpx
from simulations.a1r3 import run as prior
from simulations.scale04 import run as base
from simulations.scale02.run import T,B,U,V,W,GOAL,OTHER,F,M,S
from simulations.a1r2.run import NOVEL,STRATEGY
from backend.core.execution.identity import fingerprint
from unittest.mock import patch
from datetime import datetime,timedelta,timezone
from backend.economy.treasury.allocation import ReportOffer
from .independent_service import MODEL

def port():
    with socket.socket() as s:s.bind(("127.0.0.1",0));return s.getsockname()[1]

class NetworkWorld(prior.CapacityWorld):
    def __init__(self,path,services,reopen=False):
        super().__init__(path,services,reopen)
        self.children=[];self.api_process=None;self.live_base=None
    def local_env(self):
        env=dict(self.services.env)
        # Actual localhost subprocesses must not dispatch credentials to ambient proxies.
        for k in list(env):
            if k.lower() in ("all_proxy","http_proxy","https_proxy"):env.pop(k)
        env["NO_PROXY"]="127.0.0.1,localhost,::1"
        env["no_proxy"]=env["NO_PROXY"]
        env.update(PYTHONDONTWRITEBYTECODE="1",LANGCHAIN_TRACING_V2="false",LANGSMITH_TRACING="false")
        return env
    def launch(self,name,args,env=None):
        f=(self.path/(name+".log")).open("ab")
        p=subprocess.Popen([sys.executable,*args],env=env or self.local_env(),stdout=f,stderr=subprocess.STDOUT)
        f.close();self.children.append(p);return p
    def write_credentials(self,path,key):
        tmp=path.with_suffix(".tmp");tmp.write_text(json.dumps({T:key}));tmp.chmod(0o600);tmp.replace(path)
    async def services_ready(self):
        async with httpx.AsyncClient(trust_env=False,timeout=2) as c:
            for _ in range(100):
                try:
                    a=await c.get(f"http://127.0.0.1:{self.model_port}/api/tags")
                    b=await c.post(f"http://127.0.0.1:{self.gateway_port}/v1/paper/health",
                         json={"tenant":T,"args":[]},headers={"Authorization":"Bearer "+self.gateway_key})
                    if a.status_code==b.status_code==200:return
                except httpx.HTTPError:pass
                await asyncio.sleep(.05)
        raise AssertionError("Independent endpoints not ready")
    async def boot(self,*,held=False):
        if self.live_base:return
        self.gateway_port,self.model_port,self.api_port=port(),port(),port()
        self.gateway_key=secrets.token_urlsafe(40)
        self.gateway_creds=self.path/"gateway-private.json";self.client_creds=self.path/"runtime-private.json"
        self.gateway_state=self.path/"gateway-state.txt";self.model_state=self.path/"model-state.txt"
        self.write_credentials(self.gateway_creds,self.gateway_key);self.write_credentials(self.client_creds,self.gateway_key)
        self.launch("gateway",["-m","simulations.a1r4.independent_service","--mode","gateway","--port",str(self.gateway_port),
             "--state",str(self.gateway_state),"--credentials",str(self.gateway_creds),"--provider",str(self.provider.path),"--log",str(self.path/"gateway-calls.jsonl")])
        self.launch("model",["-m","simulations.a1r4.independent_service","--mode","model","--port",str(self.model_port),
             "--state",str(self.model_state),"--log",str(self.path/"model-calls.jsonl")])
        await self.services_ready()
        self.api_env=self.local_env()|{"ENVIRONMENT":"staging","DEBUG":"false",
            "DATABASE_URL":self.services.postgres(self.database,"tgse_runtime"),
            "JWT_SECRET_KEY":os.environ["JWT_SECRET_KEY"],"NATS_ENABLED":"true","NATS_URL":self.services.url,
            "RATE_LIMIT_ENABLED":"false","OTEL_ENABLED":"false","CANONICAL_RUNTIME_MODE":"paper",
            "CANONICAL_TENANTS":json.dumps([T]),"CANONICAL_BROKER_NAMESPACE":self.database[:40],
            "PAPER_GATEWAY_URL":f"http://127.0.0.1:{self.gateway_port}","PAPER_GATEWAY_CREDENTIAL_FILE":str(self.client_creds),
            "PAPER_MODEL_URL":f"http://127.0.0.1:{self.model_port}","PAPER_MODEL_NAME":MODEL,
            "PAPER_WORK_LEASE_SECONDS":"5" if self.path.name in ("H238","H239") else "60"}
        await self.start_api()
    async def start_api(self):
        launcher=os.environ.get("TGSE_R4_SHADOW_ENTRY")
        args=([launcher] if launcher else ["-m","uvicorn"])+["backend.main:app","--host","127.0.0.1","--port",str(self.api_port),"--no-access-log"]
        self.api_process=self.launch("actual-api",args,self.api_env)
        self.live_base=f"http://127.0.0.1:{self.api_port}"
        await self.wait_health(200)
        await self.req("GET","/health",user=None)
    async def stop_api(self):
        if self.api_process and self.api_process.poll() is None:
            self.api_process.terminate()
            await asyncio.to_thread(self.api_process.wait,15)
        self.live_base=None
    async def wait_health(self,expected,timeout=30):
        deadline=time.monotonic()+timeout
        async with httpx.AsyncClient(trust_env=False,timeout=2) as c:
            while time.monotonic()<deadline:
                if self.api_process and self.api_process.poll() is not None:raise AssertionError("Configured actual API exited; see actual-api.log")
                try:
                    r=await c.get(self.live_base+"/health")
                    if r.status_code==expected:
                        if expected==200:self.check("actual configured mode",r.json()["mode"],"paper")
                        return
                except httpx.HTTPError:pass
                await asyncio.sleep(.15)
        raise AssertionError("Expected configured health not observed")
    async def req(self,method,url,body=None,user=U,token=None,expected=200):
        if not self.live_base:return await super().req(method,url,body,user=user,token=token,expected=expected)
        headers={}
        if user:headers["Authorization"]="Bearer "+self.tokens[user]
        if token:headers["Idempotency-Key"]=token
        async with httpx.AsyncClient(trust_env=False,base_url=self.live_base,timeout=40) as client:
            r=await client.request(method,url,json=body,headers=headers)
        data=r.json() if r.content else None
        self.http.append({"method":method,"url":url,"principal":user,"key":token,"body":body,"status":r.status_code,"response":data})
        self.check(method+" "+url,r.status_code,expected)
        return data
    async def finish_members(self,job,n=0):
        await self.drain()
        return (await self.history(job))["occurrences"][n]["members"]
    async def halt(self):
        await self.stop_api()
        for p in reversed(self.children):
            if p.poll() is None:
                p.terminate()
                try:await asyncio.to_thread(p.wait,10)
                except subprocess.TimeoutExpired:p.kill();p.wait()
        for private in (getattr(self,"client_creds",None),getattr(self,"gateway_creds",None)):
            if private and private.exists():private.unlink()
    def calls_of(self,name):
        p=self.path/(name+"-calls.jsonl")
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
    async def actual_idle(self):
        await self.wait_until(lambda:not any(r["state"] in ("queued","executing") for r in self.repo.tenant_snapshot(T)["commands"].values()),timeout=50)
    async def await_mission(self,view):
        await self.actual_idle()
        response=await self.req("GET",M+"/"+view["id"])
        self.check("configured actual mission completed",response["status"],"completed")
        return response
    async def actual_training(self):
        f,r=await self.report(single=True,token="separate-training")
        await self.actual_idle()
        view=await self.report_view(f,r)
        self.check("configured actual report completion",view["status"],"completed")
        self.check("independent reviewer qualification consumed",await self.wait_supported(T,"reviewer","artifact:review"),True)
        return f,r,view

async def scenario(w,i):
    C=w.check
    if i==232:
        await w.boot()
        a=await w.submit(goal=NOVEL,token="new-goal")
        answer=await w.await_mission(a)
        C("actual configured ILE four records",len(answer["result"]["artifacts"][0]["ids"]),4)
        await w.actual_training()
        C("native model calls used configured local adapter",all(x.get("model")==MODEL for x in w.calls_of("model") if x["status"]==200),True)
        C("actual model invocation observed",len(w.calls_of("model"))>3,True)
        C("independent provider recorded work",any(x["method"]=="issue" and x["status"]==200 for x in w.calls_of("gateway")),True)
    elif i==233:
        await w.boot()
        a=await w.submit(token="restart-once");await w.await_mission(a)
        before=w.cash()
        n=len([x for x in w.calls_of("gateway") if x["method"]=="issue" and x["status"]==200])
        await w.stop_api();await w.start_api()
        b=await w.submit(token="restart-once");C("restart retained canonical identity",a["id"],b["id"])
        C("restart no duplicate incurred effect",w.cash(),before)
        C("gateway receipt not reissued",len([x for x in w.calls_of("gateway") if x["method"]=="issue" and x["status"]==200]),n)
        new=secrets.token_urlsafe(40);w.write_credentials(w.gateway_creds,new)
        await w.wait_health(503)
        await w.submit(token="unauthorized-gateway",expected=503)
        C("credential mismatch no new effect",w.cash(),before)
        w.write_credentials(w.client_creds,new);await w.wait_health(200)
        w.client_creds.chmod(0o644);await w.wait_health(503)
        await w.submit(token="exposed-credential-file",expected=503)
        w.client_creds.chmod(0o600);await w.wait_health(200)
        b=await w.submit(goal=OTHER,token="rotated-gateway");await w.await_mission(b)
        C("rotated credentials consumed next actual work",w.cash(),before-25)
        await w.req("GET","/api/v1/revenue/dashboard",user=V,expected=403)
        async with httpx.AsyncClient(trust_env=False) as c:
            r=await c.post(f"http://127.0.0.1:{w.gateway_port}/v1/paper/records",json={"tenant":B,"args":[]},headers={"Authorization":"Bearer "+new})
            C("gateway credential bound to exact tenant",r.status_code,403)
    elif i==234:
        await w.boot();before=w.cash()
        w.model_state.write_text("no-model");await w.wait_health(503)
        await w.submit(token="model-not-available",expected=503)
        w.model_state.write_text("malformed");await w.wait_health(200)
        await w.submit(token="bad-guardian",expected=403)
        C("malformed guardian no admission or cost",w.cash(),before)
        w.model_state.write_text("normal")
        await w.submit(goal=GOAL+" Send emails to the companies.",token="untrusted-restriction",expected=422)
        C("unapproved contact no paper cost",w.cash(),before)
        w.gateway_state.write_text("wrong-scope");await w.wait_health(503)
        await w.submit(token="foreign-paper-envelope",expected=503)
        w.gateway_state.write_text("normal");await w.wait_health(200)
        a=await w.submit(token="real-recovery");await w.await_mission(a)
    elif i==235:
        await w.boot()
        await w.actual_training()
        raw=await w.signal("configured-customer",NOVEL,1200)
        start=(datetime.now(timezone.utc)+timedelta(seconds=10)).replace(microsecond=0).isoformat()
        w.provider.seed_market(T,U,"fixture-market",start,[{"id":raw["identity"],"goal":raw["goal"]}])
        policy={"fixture_only":True,"market":"fixture-market","goals":[GOAL,OTHER],"max_offer_liability_cents":400,
                "max_total_liability_cents":800,"portfolio_version":3,"max_members_per_slot":1,
                "max_outstanding_contracts":2,"max_outstanding_liability_cents":800,
                "internal_goals":[GOAL,OTHER],"max_internal_liability_cents":400,
                "strategy":{**STRATEGY,"acquisition_cap_cents":100,"max_quotes_per_slot":1}}
        j=await w.req("POST",S,{"name":"Configured real timer","agent_id":"agent-"+T,"trigger_type":"interval",
             "interval_seconds":60,"max_runs":1,"nominal_start":start,"mission_payload":{"economic_cycle":policy}},token="actual-timer",expected=201)
        await w.wait_until(lambda:bool(w.repo.tenant_snapshot(T)["occurrences"]),timeout=50)
        await w.actual_idle()
        history=await w.history(j)
        selected=history["occurrences"][0]["decision"]["selected"];C("actual native nominal chooses acquired demand",len(selected),1)
        c=selected[0];o=ReportOffer(**w.provider.opportunity(T,c))
        view=await w.contract(o);C("configured independent report awaits customer",view["status"],"awaiting_customer")
        digest=w.provider.accept(T,c,w.key(view["run_id"]),view["report"]["binding"]["artifact_digest"],o.collectible_cents)
        pay=w.provider.pay(T,c,digest,o.collectible_cents)
        # settlement comes only from independently inserted fixture fact.
        await w.reconcile(o,pay)
        C("paper income from actual separate provider", (await w.enterprise_view())["paper"]["tenant_recognized_revenue_cents"],1200)
        C("actual separate provider quote occurred",any(x["method"]=="submit_fixture_offer" and x["status"]==200 for x in w.calls_of("gateway")),True)
        before=w.cash();await w.stop_api();await w.start_api()
        C("restart exact paper book before new work",w.cash(),before)
        C("actual same old receipt still settled",(await w.contract(o))["recognized_revenue_cents"],1200)
    elif i==236:
        await w.boot()
        before=w.cash()
        for variant in ("wrong-model","wrong-tool"):
            w.model_state.write_text(variant)
            count=len([x for x in w.calls_of("gateway") if x["method"]=="records"])
            a=await w.submit(token=variant)
            await w.actual_idle()
            view=await w.req("GET",M+"/"+a["id"])
            C("unqualified plan definitively fails",view["status"],"failed")
            C("no research source touched under rejected plan",len([x for x in w.calls_of("gateway") if x["method"]=="records"]),count)
            C("known no-effect releases paper cash",w.cash(),before)
            row=w.repo.tenant_snapshot(T)["commands"][w.key(a["id"])]
            C("known no-effect rather than unknown execution",row["state"],"failed")
        w.model_state.write_text("normal")
        for name,override in (("production",{"ENVIRONMENT":"production"}),("remote-gateway",{"PAPER_GATEWAY_URL":"http://example.invalid:9000"}),
            ("database-admin",{"DATABASE_URL":w.services.postgres(w.database)}),("missing-model",{"PAPER_MODEL_NAME":""}),
            ("no-namespace",{"CANONICAL_BROKER_NAMESPACE":""})):
            p=w.launch("reject-"+name,["-m","uvicorn","backend.main:app","--host","127.0.0.1","--port",str(port()),"--no-access-log"],w.api_env|override)
            code=await asyncio.to_thread(p.wait,25)
            C("invalid startup refused: "+name,code!=0,True)
        async with httpx.AsyncClient(trust_env=False) as c:
            r=await c.post(f"http://127.0.0.1:{w.gateway_port}/v1/paper/seed_records",json={"tenant":T,"args":[]},
                           headers={"Authorization":"Bearer "+w.gateway_key})
            C("provider credential does not authorize seeding or arbitrary method",r.status_code,404)
        a=await w.submit(goal=OTHER,token="allowed-model");await w.await_mission(a)
    elif i==237:
        await clean_install(w)
    elif i==238:
        await w.boot();before=w.cash()
        w.gateway_state.write_text("commit-hold")
        created=await w.submit(token="actual-process-kill")
        k=w.key(created["id"])
        await w.wait_until(lambda:any(x["method"]=="issue" and x["status"]==202 for x in w.calls_of("gateway")),timeout=25)
        rid="fixture:"+fingerprint([T,k,"work"])
        C("independent provider committed before actual process kill",bool(w.provider.read(T,rid)),True)
        C("canonical receipt not yet acknowledged",any(x["command"]==k for x in w.repo.tenant_snapshot(T)["receipts"].values()),False)
        w.api_process.kill()
        code=await asyncio.to_thread(w.api_process.wait,10)
        C("actual backend SIGKILL",code,-9)
        w.live_base=None
        w.gateway_state.write_text("normal")
        await w.start_api()
        await w.wait_until(lambda:w.repo.tenant_snapshot(T)["commands"][k]["state"]=="succeeded",timeout=35)
        await w.await_mission(created)
        row=w.repo.tenant_snapshot(T)["commands"][k]
        C("actual operational lease caused new generation",row["generation"],2)
        C("actual independent receipt charged once",w.cash(),before-25)
        C("one canonical receipt for crashed command",sum(x["command"]==k for x in w.repo.tenant_snapshot(T)["receipts"].values()),1)
        C("no repeated provider issue after crash",sum(x["method"]=="issue" and x["status"]==202 for x in w.calls_of("gateway")),1)
        replay=await w.submit(token="actual-process-kill")
        C("same user idempotent command after recovery",replay["id"],created["id"])
        C("replay does not charge twice",w.cash(),before-25)
    elif i==239:
        await w.boot()
        w.model_state.write_text("slow")
        a=await w.submit(token="long-model-work")
        await w.await_mission(a)
        k=w.key(a["id"]);state=w.repo.tenant_snapshot(T)
        C("actual slow external model work renewed active operational lease",
            any(e["command"]==k and e["kind"]=="lease_renewed" for e in state["events"].values()),True)
        C("renewal preserves same attempt identity",state["commands"][k]["generation"],1)
    elif i==240:
        await w.boot()
        a=await w.submit(goal=NOVEL,token="operator-surface");await w.await_mission(a)
        await operator_surfaces(w)
    else:raise ValueError(i)

async def clean_install(w):
    """A new migrated DB with no seeded identity, agent, policy or treasury."""
    from sqlalchemy import create_engine
    from backend.core.execution.postgres_repository import PostgresRepository
    from backend.core.execution.identity import identity
    await w.boot();await w.stop_api()
    fresh="fresh_"+fingerprint(str(w.path))[:24]
    w.services.create_db(fresh)
    dburl=w.services.postgres(fresh,"tgse_runtime")
    # Start original app in setup-only mode; native public registration creates tenant.
    p=w.launch("setup-api",["-m","uvicorn","backend.main:app","--host","127.0.0.1","--port",str(w.api_port),"--no-access-log"],
        w.api_env|{"DATABASE_URL":dburl,"CANONICAL_RUNTIME_MODE":"disabled"})
    w.api_process=p;w.live_base=f"http://127.0.0.1:{w.api_port}"
    await w.wait_health(503)
    password="paper-fixture-only-password!"
    user=await w.req("POST","/api/v1/auth/register",{"email":"new@example.com","password":password,"name":"Paper operator"},user=None,expected=201)
    tenant,uid=user["tenant_id"],user["id"]
    await w.req("POST","/api/v1/auth/register",{"email":"uninvited@example.com","password":password,"name":"Uninvited","tenant_id":tenant},user=None,expected=403)
    login=await w.req("POST","/api/v1/auth/login",{"email":"new@example.com","password":password},user=None)
    w.tokens[U]=login["access_token"]
    await w.req("GET","/api/v1/revenue/dashboard",expected=503)
    await w.stop_api()
    engine=create_engine(dburl)
    repo=PostgresRepository(engine,w.provider,[tenant])
    assert not repo.tenant_snapshot(tenant)["books"]
    # Operator writes only a fresh explicit paper context via existing owners.
    key=secrets.token_urlsafe(40)
    for path in (w.client_creds,w.gateway_creds):
        path.write_text(json.dumps({tenant:key}));path.chmod(0o600)
    # Independent records seeded by external-world controller, not Nested operator.
    source=[dict(r,id=tenant+"-"+r["id"]) for r in w.provider.records(T)]
    w.provider.seed_records(tenant,source)
    env=w.api_env|{"DATABASE_URL":dburl,"CANONICAL_TENANTS":json.dumps([tenant]),"CANONICAL_BROKER_NAMESPACE":fresh}
    cmd=[sys.executable,"-m","scripts.provision_paper","--tenant",tenant,"--principal",uid,"--agent","paper-actor","--confirm-paper-only"]
    async def provision(args):
        proc=await asyncio.create_subprocess_exec(*args,env=env,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
        out,err=await proc.communicate()
        with (w.path/"provision.log").open("ab") as f:f.write(out+err)
        return proc.returncode,out
    status,out=await provision(cmd);w.check("explicit actual operator provision",status,0)
    status,out=await provision(cmd);w.check("exact operator re-provision is idempotent",status,0)
    w.check("idempotent paper setup result",json.loads(out.decode().splitlines()[-1])["status"],"already-configured")
    w.check("paper treasury genesis only once",len(repo.tenant_snapshot(tenant)["journals"]),1)
    bad=cmd.copy();bad[bad.index("paper-actor")]="different-actor"
    status,_=await provision(bad);w.check("conflicting bootstrap cannot overwrite authority",status!=0,True)
    w.api_env=env;await w.start_api()
    login=await w.req("POST","/api/v1/auth/login",{"email":"new@example.com","password":password},user=None)
    w.tokens[U]=login["access_token"]
    created=await w.req("POST",M,{"objective":NOVEL,"agent_id":"paper-actor","priority":"normal"},token="fresh-install",expected=201)
    await w.wait_until(lambda:bool(repo.tenant_snapshot(tenant)["commands"]) and all(r["state"] in ("succeeded","failed","cancelled") for r in repo.tenant_snapshot(tenant)["commands"].values()),timeout=45)
    view=await w.req("GET",M+"/"+created["id"])
    w.check("actual clean installation runs unfamiliar mission",view["status"],"completed")
    w.check("actual result verified four independent records",len(view["result"]["artifacts"][0]["ids"]),4)
    current=repo.tenant_snapshot(tenant);w.check("one ordinary paper incurred work charge",len([j for j in current["journals"].values() if j["postings"].get("expense")]),1)
    from sqlalchemy.orm import Session
    from backend.database.models import User
    with Session(engine) as db:db.get(User,uid).is_active=False;db.commit()
    await w.req("POST","/api/v1/auth/login",{"email":"new@example.com","password":password},user=None,expected=401)
    await w.req("POST","/api/v1/auth/refresh",{"refresh_token":login["refresh_token"]},user=None,expected=401)
    await w.req("GET","/api/v1/revenue/dashboard",expected=401)
    with Session(engine) as db:db.get(User,uid).is_active=True;db.commit()
    (w.path/"fresh-state.json").write_text(json.dumps(current,indent=2))
    await w.stop_api()
    w.services.dump(fresh,w.path/"fresh-database-readback.sql");engine.dispose()

async def operator_surfaces(w,*,native=False):
    import tempfile
    from sqlalchemy.orm import Session
    from backend.database.models import User
    from backend.api.routes.auth import hash_password
    from starlette.applications import Starlette
    from starlette.routing import Route,Mount
    from starlette.responses import FileResponse,Response
    from starlette.staticfiles import StaticFiles
    from playwright.async_api import async_playwright
    import uvicorn
    password="disposable-browser-password!"
    with Session(w.sync) as db:
        u=db.get(User,U);u.email="paper-operator@example.com";u.password_hash=hash_password(password);db.commit()
    dist=Path("frontend/dist").resolve()
    assert (dist/"index.html").exists(),"Built frontend required"
    async def proxy(request):
        # Isolated test ingress proxies only selected actual backend paths.
        target=w.live_base+request.url.path
        if request.url.query:target+="?"+request.url.query
        headers={k:v for k,v in request.headers.items() if k.lower() in ("authorization","content-type","idempotency-key")}
        async with httpx.AsyncClient(trust_env=False,timeout=40) as c:
            result=await c.request(request.method,target,headers=headers,content=await request.body())
        return Response(result.content,status_code=result.status_code,media_type=result.headers.get("content-type"))
    async def page(request):return FileResponse(dist/"index.html")
    app=Starlette(routes=[Route("/api/{path:path}",proxy,methods=["GET","POST"]),Route("/health",proxy),
                          Mount("/assets",StaticFiles(directory=dist/"assets")),Route("/{path:path}",page)])
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen();url=f"http://127.0.0.1:{sock.getsockname()[1]}"
    server=uvicorn.Server(uvicorn.Config(app,lifespan="off",log_level="warning",access_log=False));job=asyncio.create_task(server.serve(sockets=[sock]))
    try:
        for _ in range(100):
            if server.started:break
            await asyncio.sleep(.025)
        assert server.started
        async with async_playwright() as pw:
            browser=await pw.chromium.launch(executable_path=os.environ["TGSE_BROWSER"],args=["--no-sandbox","--disable-dev-shm-usage"])
            ctx=await browser.new_context();p=await ctx.new_page()
            await p.goto(url+"/login")
            await p.locator('input[type="email"]').fill("paper-operator@example.com")
            await p.locator('input[type="password"]').fill(password)
            async with p.expect_response(lambda r:"/api/v1/auth/login" in r.url) as result:
                await p.locator('button[type="submit"]').click()
            resp=await result.value;w.check("actual browser login through configured API",resp.status,200)
            token=(await resp.json())["access_token"]
            await p.wait_for_url("**/overview",timeout=15000)
            async with p.expect_response(lambda r:"/api/v1/revenue/dashboard" in r.url) as result:
                await p.goto(url+"/revenue")
            resp=await result.value;resp_json=await resp.json();w.check("authenticated browser GET",resp.status,200)
            await p.get_by_text("Configured paper runtime",exact=True).wait_for(timeout=15000)
            await p.get_by_text("Paper simulation • real income not verified.",exact=False).wait_for(timeout=15000)
            w.check("actual UI fixture expense visible",await p.get_by_text("Fixture expense: $0.25",exact=True).count(),1)
            prior=await w.enterprise_view()
            w.check("browser and direct configured API read same truth",resp_json["enterprise"],prior)
            with tempfile.TemporaryDirectory(dir=w.path) as home:
                cfg=Path(home)/".omnipath";cfg.mkdir()
                (cfg/"config.json").write_text(json.dumps({"api_url":w.live_base,"token":token}))
                result=await asyncio.create_subprocess_exec(sys.executable,"-m","cli.omnipath","enterprise",env=w.local_env()|{"HOME":home},stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
                out,err=await result.communicate()
                w.check("actual configured CLI exit",result.returncode,0)
                w.check("same API/browse/CLI enterprise projection",json.loads(out),prior)
            if native:
                await p.goto(url+"/missions")
                await p.get_by_text("ILE native",exact=False).wait_for(timeout=15000)
                await p.get_by_text("$0.25 paper",exact=True).wait_for(timeout=15000)
                w.check("actual browser shows independent ILE provenance",await p.get_by_text("ILE native",exact=False).count(),1)
                w.check("actual browser labels paper cost separately",await p.get_by_text("$0.25 paper",exact=True).count(),1)
                (w.path/"native-mission-browser.txt").write_text(await p.locator("body").inner_text())
                await p.screenshot(path=w.path/"native-mission-browser.png",full_page=True)
            (w.path/"configured-browser-visible.txt").write_text(await p.locator("body").inner_text())
            await p.screenshot(path=w.path/"configured-browser.png",full_page=True)
            async with p.expect_response(lambda r:"/api/v1/auth/logout" in r.url) as result:
                await p.get_by_title("Click to logout").click()
            resp=await result.value;w.check("native browser logout",resp.status,204)
            await p.wait_for_url("**/login")
            async with httpx.AsyncClient(trust_env=False) as c:
                denied=await c.get(w.live_base+"/api/v1/revenue/dashboard",headers={"Authorization":"Bearer "+token})
                w.check("old browser access token revoked by actual auth owner",denied.status_code,401)
            await ctx.close();await browser.close()
    finally:
        server.should_exit=True
        await asyncio.wait_for(job,10)

async def extras(w,i):
    if i<=231:return await prior.extras(w,i)
    try:await scenario(w,i)
    finally:await w.halt()

def main():
    with patch.object(base,"PostgresWorld",NetworkWorld),patch.object(base,"extras",extras):return base.main()
if __name__=="__main__":raise SystemExit(main())
