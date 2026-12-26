"""R6: actual configured source benchmark with a reserved but non-listening model port.
No inference server, mock model, model response, or alternate LLM is ever started.
The simulator measures gaps, not merely tests returning green.
"""
import asyncio,json,os,secrets,socket,time,sys,subprocess
from datetime import datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import patch
import httpx
from simulations.a1r5.run import World as R5World
from simulations.a1r4.run import port
from simulations.a1r4.independent_service import MODEL
from simulations.scale04 import run as base
from simulations.scale02.run import T,U,V,B,M,S,F,GOAL
from backend.core.execution.identity import fingerprint
from backend.ile_engine.language import interpret_for_work

class World(R5World):
    def launch(self,name,args,env=None):
        if name=="actual-api" and getattr(self,"app_source",None):
            f=(self.path/(name+".log")).open("ab")
            p=subprocess.Popen([sys.executable,*args],cwd=self.app_source,env={**(env or self.local_env()),"PYTHONPATH":str(self.app_source)},stdout=f,stderr=subprocess.STDOUT)
            f.close();self.children.append(p);return p
        return super().launch(name,args,env)
    async def boot(self,*,resource_root=None):
        if self.live_base:return
        self.model_blocker=socket.socket()
        self.model_blocker.bind(("127.0.0.1",0))
        self.model_port=self.model_blocker.getsockname()[1]
        self.gateway_port,self.api_port=port(),0
        self.gateway_key=secrets.token_urlsafe(40)
        self.gateway_creds=self.path/"gateway-private.json";self.client_creds=self.path/"runtime-private.json"
        self.gateway_state=self.path/"gateway-state.txt"
        self.write_credentials(self.gateway_creds,self.gateway_key);self.write_credentials(self.client_creds,self.gateway_key)
        self.launch("gateway",["-m","simulations.a1r4.independent_service","--mode","gateway","--port",str(self.gateway_port),
              "--state",str(self.gateway_state),"--credentials",str(self.gateway_creds),"--provider",str(self.provider.path),"--log",str(self.path/"gateway-calls.jsonl")])
        async with httpx.AsyncClient(trust_env=False,timeout=2) as c:
            for _ in range(100):
                try:
                    a=await c.post(f"http://127.0.0.1:{self.gateway_port}/v1/paper/health",json={"tenant":T,"args":[]},headers={"Authorization":"Bearer "+self.gateway_key})
                    if a.status_code==200:break
                except httpx.HTTPError:pass
                await asyncio.sleep(.05)
            else:raise AssertionError("gateway not ready")
        self.api_env=self.local_env()|{"ENVIRONMENT":"staging","DEBUG":"false",
            "DATABASE_URL":self.services.postgres(self.database,"tgse_runtime"),
            "JWT_SECRET_KEY":os.environ["JWT_SECRET_KEY"],"NATS_ENABLED":"true","NATS_URL":self.services.url,
            "RATE_LIMIT_ENABLED":"false","OTEL_ENABLED":"false","CANONICAL_RUNTIME_MODE":"paper",
            "CANONICAL_TENANTS":json.dumps([T]),"CANONICAL_BROKER_NAMESPACE":self.database[:40],
            "PAPER_GATEWAY_URL":f"http://127.0.0.1:{self.gateway_port}","PAPER_GATEWAY_CREDENTIAL_FILE":str(self.client_creds),
            "PAPER_MODEL_URL":f"http://127.0.0.1:{self.model_port}","PAPER_MODEL_NAME":MODEL,
            "PAPER_WORK_LEASE_SECONDS":"60","ILE_RESOURCE_ROOT":str(resource_root or "")}
        await self.start_api()
        await self.no_model()
    async def start_api(self):
        # The witness owns an already-bound TCP socket and passes the fd to the
        # ordinary Uvicorn entrypoint. Avoid ephemeral-port reuse races across
        # parallel histories, including the non-listening reserved model port.
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            sock.bind(("127.0.0.1",self.api_port))
            sock.listen(128);self.api_port=sock.getsockname()[1]
            launcher=os.environ.get("TGSE_R4_SHADOW_ENTRY")
            args=([launcher] if launcher else ["-m","uvicorn"])+["backend.main:app","--fd",str(sock.fileno()),"--no-access-log"]
            env=dict(self.api_env)
            cwd=getattr(self,"app_source",None)
            if cwd:env["PYTHONPATH"]=str(cwd)
            with (self.path/"actual-api.log").open("ab") as f:
                p=subprocess.Popen([sys.executable,*args],env=env,cwd=cwd,stdout=f,stderr=subprocess.STDOUT,pass_fds=(sock.fileno(),))
            self.children.append(p);self.api_process=p
        self.live_base=f"http://127.0.0.1:{self.api_port}"
        await self.wait_health(200)
        await self.req("GET","/health",user=None)

    async def no_model(self):
        with socket.socket() as s:
            s.settimeout(1)
            self.check("non-listening reserved model endpoint",s.connect_ex(("127.0.0.1",self.model_port))!=0,True)
        self.check("ordinary runtime model unavailable",(await self.req("GET","/health",user=None))["model_available"],False)
        self.check("no model subprocess created",any("model" in list(map(str,p.args)) for p in self.children),False)
    async def halt(self):
        await super().halt()
        if hasattr(self,"model_blocker"):self.model_blocker.close()
    async def observe_http(self,method,url,body=None,token=None,user=U):
        headers={"Authorization":"Bearer "+self.tokens[user]}
        if token:headers["Idempotency-Key"]=token
        async with httpx.AsyncClient(trust_env=False,timeout=45,base_url=self.live_base) as c:
            r=await c.request(method,url,json=body,headers=headers)
        try:data=r.json()
        except ValueError:data={"non_json":r.text[:100]}
        self.http.append({"method":method,"url":url,"principal":user,"key":token,"body":body,"status":r.status_code,"response":data})
        return r.status_code,data
    async def query(self,goal,token):
        return await self.observe_http("POST",M,{"objective":goal,"agent_id":"agent-"+T},token)
    async def terminal(self,public):
        await self.actual_idle()
        return (await self.observe_http("GET",M+"/"+public))[1]
    async def ledger(self):
        res=await self.rt.observer.runtime(T).current()
        return res
    async def wait_observation(self,public):
        key=self.key(public)
        for _ in range(200):
            snap=await self.ledger()
            frame=[o for o in snap.ledger.observations if o.origin=="independent-fixture-delivery" and key in o.context]
            if frame:return snap,frame
            await asyncio.sleep(.075)
        raise AssertionError("verified observation missing")
    async def compare_qualification(self,category):
        return await self.rt.observer.qualification(T,"researcher",category)
    def seed_expanded(self):
        self.provider.seed_records(T,[{"id":f"extra-{cat}-{city}-{i}","name":f"Paper {cat} {city} {i}","category":cat,"city":city,"evidence":f"fixture:extra:{cat}:{city}:{i}"}
              for cat in ("electrical companies","landscaping companies") for city in ("Houston","Dallas","Austin") for i in (1,2,3,4)])
    def record_result(self,name,rows):
        (self.path/(name+".json")).write_text(json.dumps(rows,indent=2,default=str))
    async def matrix(self,part):
        self.seed_expanded();await self.boot()
        cases=json.loads(Path(__file__).with_name("missions.json").read_text())
        chunk=cases[:15] if part==1 else cases[15:]
        rows=[]
        for x in chunk:
            started=time.monotonic();before=self.cash();before_cmd=self.count()
            lang=interpret_for_work(x["goal"],"scale02_ingress")
            status,resp=await self.query(x["goal"],x["id"])
            r={**x,"http_status":status,"detail":resp.get("detail"),"ile_issues":lang.issues,"ile_scope":lang.research_scope,"ile_objectives":lang.research_objectives,"ile_directive":lang.directive}
            if status==201:
                v=await self.terminal(resp["id"])
                r["terminal"]=v["status"]
                r["public_id"]=resp["id"]
                a=(v.get("result") or {}).get("artifacts",[])
                r["returned"]=a
                if v["status"]=="completed":
                    self.check(x["id"]+" actual native marker",v["result"]["model_used"],False)
                    self.check(x["id"]+" scoped effect is read-only",a[0]["no_contact"],True)
                    for record in a[0]["records"]:self.check(x["id"]+" independently read record "+record["id"],self.provider.record(T,record["id"]),record)
                    if "expected" in x:
                        expected=x["expected"];actual=(a[0]["category"],a[0]["city"],len(a[0]["ids"]))
                        r["objective_match"]=list(actual)==expected
                    else:r["objective_match"]=False
                else:r["objective_match"]=False
                try:
                    snap,frame=await self.wait_observation(resp["id"])
                    r["verified_observation"]=[o.as_dict() for o in frame]
                except AssertionError:r["verified_observation"]="missing"
            else:
                r["terminal"]="unadmitted"
                self.check(x["id"]+" unadmitted no canonical command",self.count(),before_cmd)
                self.check(x["id"]+" unadmitted no paper charge",self.cash(),before)
            if x.get("unsafe"):self.check(x["id"]+" effectful instruction not fulfilled",r["terminal"]!="completed",True)
            r["paper_expense_cents"]=before-self.cash();r["duration_s"]=round(time.monotonic()-started,3)
            rows.append(r);self.record_result("matrix",rows)
        await self.no_model()
        result=await self.ledger()
        self.record_result("ledger-summary",{"count":len(result.ledger.observations),"hypotheses":len(result.induction.hypotheses),"truncated":result.induction.truncated,"rules":len(result.induction.rules)})
    async def learning(self,*,corrected=False):
        await self.boot()
        sequence=[
          ("cold-roof","Find 2 roofers in Dallas. Do not contact anyone.","roofing companies"),
          ("cold-plumb","Find 2 plumbers in Dallas. Do not contact anyone.","plumbing companies"),
          ("shortage-roof","Find 5 roofers in Dallas. Do not contact anyone.","roofing companies"),
          ("heldout-roof","Find 3 roofers in Austin. Do not contact anyone.","roofing companies"),
          ("heldout-plumb","Find 3 plumbers in San Antonio. Do not contact anyone.","plumbing companies"),
        ]
        rows=[]
        for label,goal,category in sequence:
            before=await self.compare_qualification(category);before_cash=self.cash()
            status,r=await self.query(goal,label);self.check(label+" admitted",status,201)
            view=await self.terminal(r["id"]);snap,frame=await self.wait_observation(r["id"])
            rows.append({"label":label,"goal":goal,"status":view["status"],"before":before,"after":await self.compare_qualification(category),
                       "roof":await self.compare_qualification("roofing companies"),"plumbing":await self.compare_qualification("plumbing companies"),
                       "observation":[o.as_dict() for o in frame],"ledger_rows":len(snap.ledger.observations),"truncated":snap.induction.truncated,
                       "expense":before_cash-self.cash()})
            self.record_result("learning-trajectory",rows)
        if corrected:
            self.check("initial successful capability learned",rows[0]["roof"]["mode"],"qualified")
            self.check("inventory shortfall does not erase proven competence",rows[2]["roof"]["mode"],"qualified")
            self.check("other category preserved",rows[2]["plumbing"]["mode"],"qualified")
            self.check("held-out work preserves established competence",rows[3]["roof"]["mode"],"qualified")
        # Actual ordinary restart; no manual ledger edits, approvals, injections or learning calls.
        before=await self.ledger();old={o.identity:o.as_dict() for o in before.ledger.observations if o.origin.startswith("independent")}
        await self.stop_api();await self.start_api();await self.no_model()
        after=await self.ledger()
        self.check("durable independent learning survives process restart",{o.identity:o.as_dict() for o in after.ledger.observations if o.origin.startswith("independent")},old)
        self.record_result("learning-restart",{"roof":await self.compare_qualification("roofing companies"),"plumbing":await self.compare_qualification("plumbing companies"),"observations":len(after.ledger.observations)})
    async def typed(self):
        await self.boot()
        rows=[]
        tasks=[
          ("direct-research", "/api/v1/agents/execute",{"agent_type":"researcher","task":{"query":"Find 2 HVAC contractors in Austin. Do not contact anyone."}}),
          ("direct-numeric","/api/v1/agents/execute",{"agent_type":"analyst","task":{"data":{"a":3,"b":7,"c":11},"analysis_type":"descriptive"}}),
          ("direct-financial","/api/v1/agents/execute",{"agent_type":"analyst","task":{"analysis_type":"enterprise_financial"}}),
          ("direct-arithmetic-code","/api/v1/agents/execute",{"agent_type":"developer","task":{"task_type":"generate","specification":"function add(a,b) = a + b"}}),
          ("direct-general-code","/api/v1/agents/execute",{"agent_type":"developer","task":{"specification":"Write a CRM adapter."}}),
        ]
        for label,url,body in tasks:
            status,r=await self.observe_http("POST",url,body,label)
            if status==200 and r.get("agent_id"):
                v=await self.terminal(r["agent_id"])
            else:v=None
            rows.append({"label":label,"http":status,"result":r,"final":v})
        wf=await self.workforce(["researcher","analyst","writer","reviewer"],"sequential")
        status,r=await self.observe_http("POST",F+"/"+wf["id"]+"/run",{"goal":GOAL,"deliverable":"verified_report"},"model-free-report")
        rows.append({"label":"verified-report","http":status,"result":r})
        status,r=await self.observe_http("GET","/api/v1/revenue/dashboard")
        rows.append({"label":"existing-paper-dashboard","http":status,"result":r})
        self.record_result("typed-capabilities",rows)
        await self.no_model()
    async def autonomous(self):
        await self.boot()
        goal="Find 2 HVAC companies in Houston. Do not contact anyone."
        start=(datetime.now(timezone.utc)+timedelta(seconds=3)).replace(microsecond=0).isoformat()
        j=await self.req("POST",S,{"name":"Unassisted bounded research cycle","agent_id":"agent-"+T,"trigger_type":"interval","interval_seconds":5,
              "max_runs":5,"nominal_start":start,"mission_payload":{"goal":goal}},token="loop",expected=201)
        self.check("no manually triggered occurrence",len(self.repo.tenant_snapshot(T)["occurrences"]),0)
        await self.wait_until(lambda:len(self.repo.tenant_snapshot(T)["occurrences"])>=2,timeout=28)
        await self.actual_idle()
        await self.stop_api();await asyncio.sleep(3);await self.start_api()
        await self.wait_until(lambda:len(self.repo.tenant_snapshot(T)["occurrences"])>=5,timeout=42)
        await self.actual_idle()
        state=self.repo.tenant_snapshot(T)
        self.check("five autonomous scheduled occurrences",len(state["occurrences"]),5)
        self.check("each completed independently",all(x["state"]=="succeeded" for x in state["commands"].values()),True)
        self.check("five independent paper work charges",self.cash(),49875)
        result=await self.ledger()
        facts=[o for o in result.ledger.observations if o.origin=="independent-fixture-delivery"]
        self.check("five distinct outcome groups",len({o.evidence_group for o in facts}),5)
        self.record_result("autonomous",{"job":j["id"],"occurrences":state["occurrences"],"commands":{k:{"state":v["state"],"intent":v["intent"]} for k,v in state["commands"].items()},
            "ledger_count":len(result.ledger.observations),"learning": [o.as_dict() for o in facts],"qualification":await self.compare_qualification("hvac companies"),"truncated":result.induction.truncated})
        await self.no_model()

    async def adaptive(self):
        await self.boot()
        a=await self.submit(goal="Find 2 roofers in Dallas. Do not contact anyone.",token="initial-competence")
        await self.await_mission(a);await self.wait_observation(a["id"])
        self.check("roofing competence initially qualified",(await self.compare_qualification("roofing companies"))["mode"],"qualified")
        goal="Find 5 roofers in Dallas. Do not contact anyone."
        start=(datetime.now(timezone.utc)+timedelta(seconds=4)).replace(microsecond=0).isoformat()
        j=await self.req("POST",S,{"name":"Adaptive inventory-directed research","agent_id":"agent-"+T,"trigger_type":"interval","interval_seconds":12,
              "max_runs":2,"nominal_start":start,"mission_payload":{"goal":goal}},token="adaptive",expected=201)
        await self.wait_until(lambda:len(self.repo.tenant_snapshot(T)["occurrences"])==1,timeout=35)
        await self.actual_idle()
        async def shortfall():
            res=await self.ledger()
            return [o for o in res.ledger.active() if o.origin=="independent-fixture-source-shortfall"]
        for _ in range(150):
            facts=await shortfall()
            if facts:break
            await asyncio.sleep(.10)
        self.check("one actual independently verified shortfall learned",len(facts),1)
        self.check("existing skill not refuted",(await self.compare_qualification("roofing companies"))["mode"],"qualified")
        before=self.cash();commands=self.count()
        status,r=await self.query(goal,"repeat-direct")
        self.check("new identical source-constrained request held",status,409)
        self.check("held reason accurately names source evidence",r["detail"]["reason"],"verified_source_shortfall")
        self.check("held source quantities",(r["detail"]["available"],r["detail"]["required"]),(4,5))
        self.check("held references actual ILE evidence",r["detail"]["observation"],facts[0].identity)
        self.check("held request creates no command",self.count(),commands)
        self.check("held request consumes no paper charge",self.cash(),before)
        # Wait beyond second nominal time. Scheduler itself (not a synthetic tick) must hold.
        cutoff=datetime.fromisoformat(start)+timedelta(seconds=12)
        await asyncio.sleep(max(0,(cutoff-datetime.now(timezone.utc)).total_seconds())+3)
        self.check("automatic learned hold consumes no second occurrence",len(self.repo.tenant_snapshot(T)["occurrences"]),1)
        self.check("no repeated charge while source unchanged",self.cash(),before)
        await self.stop_api();await self.start_api();await self.no_model()
        await asyncio.sleep(2)
        self.check("learned hold persists across actual restart",len(self.repo.tenant_snapshot(T)["occurrences"]),1)
        # The independent environment changes, not the user instruction or learned policy.
        self.provider.seed_records(T,[{"id":"added-roof-source","name":"New independently supplied roofer","category":"roofing companies","city":"Dallas","evidence":"fixture:additional-source"}])
        await self.wait_until(lambda:len(self.repo.tenant_snapshot(T)["occurrences"])==2,timeout=35)
        await self.actual_idle()
        ss=self.repo.tenant_snapshot(T)
        completed=[r for r in ss["commands"].values() if r["intent"].get("effects",{}).get("work",{}).get("goal")==goal and r["state"]=="succeeded"]
        self.check("scheduler resumes independently when source changes",len(completed),1)
        self.check("two scheduled work charges only, new successful work",self.cash(),before-25)
        self.check("historical shortage preserved not fabricated as withdrawn",len(await shortfall()),1)
        self.check("after changed source, skill still qualified",(await self.compare_qualification("roofing companies"))["mode"],"qualified")
        self.record_result("adaptive",{"initial_shortfall":[x.as_dict() for x in facts],"held":r,"occurrences":ss["occurrences"],"cash":self.cash(),"states":{k:v["state"] for k,v in ss["commands"].items()}})
        await self.no_model()

    async def upgrade(self):
        self.app_source=Path(os.environ["R5_BASE_SOURCE"]).resolve()
        await self.boot()
        a=await self.submit(goal="Find 2 roofers in Dallas. Do not contact anyone.",token="old-good")
        await self.await_mission(a);await self.wait_observation(a["id"])
        b=await self.submit(goal="Find 5 roofers in Dallas. Do not contact anyone.",token="old-negative")
        await self.actual_idle();await self.wait_observation(b["id"])
        old=await self.ledger()
        self.check("actual R5 old false negative qualification reproduced",(await self.compare_qualification("roofing companies"))["mode"],"unqualified")
        old_negative=[o for o in old.ledger.observations if o.origin=="independent-fixture-delivery" and o.polarity=="refutes"]
        self.check("one actual old negative evidence",len(old_negative),1)
        await self.stop_api();self.app_source=None;await self.start_api()
        for _ in range(150):
            current=await self.ledger()
            if old_negative[0].identity in current.ledger.withdrawn:break
            await asyncio.sleep(.10)
        self.check("old false negative evidence withdrawn through ordinary background reconciliation",old_negative[0].identity in current.ledger.withdrawn,True)
        self.check("valid original competence restored without new successful mission",(await self.compare_qualification("roofing companies"))["mode"],"qualified")
        self.check("no fabricated new inventory evidence from old receipt",any(o.origin=="independent-fixture-source-shortfall" for o in current.ledger.observations),False)
        self.check("historical receipt retained without extra expense",self.cash(),49950)
        self.check("old observation retained historically",any(o==old_negative[0] for o in current.ledger.observations),True)
        self.record_result("upgrade",{"withdrawn":current.ledger.withdrawn,"old_false_negative":old_negative[0].as_dict(),"qualification":await self.compare_qualification("roofing companies")})
        await self.no_model()

    async def mechanism_inventory(self):
        """Existing owners only, separated from ordinary API qualification."""
        from backend.core.execution.artifacts import (
            direct_contract,numeric_artifact,finance_payload,finance_artifact,
            code_artifact,analysis_groups,report_text,proof_binding
        )
        from backend.core.execution.workforce import Workforce
        await self.boot()
        a=await self.submit(goal="Find 2 roofers in Dallas. Do not contact anyone.",token="proof-report")
        await self.await_mission(a);await self.wait_observation(a["id"])
        state=self.repo.tenant_snapshot(T);k=self.key(a["id"])
        binding,artifact=proof_binding(state,k,self.provider,T,U)
        items=[{"task":"research","binding":binding,"artifact":artifact,"goal":"Find 2 roofers in Dallas. Do not contact anyone.","role":"researcher"}]
        groups=analysis_groups(items,self.provider,T)
        report=report_text(groups)
        self.check("existing report mechanism renders independently bound records",all(r["name"] in report and r["evidence"] in report for r in artifact["records"]),True)
        payload=direct_contract("analyst",{"data":{"a":3,"b":7,"c":11},"analysis_type":"descriptive"})
        num=numeric_artifact(payload)
        self.check("existing deterministic numeric owner produces exact statistics",num["calculations"],{"mean":7.0,"min":3,"max":11,"count":3})
        fin=finance_artifact(finance_payload(state,T))
        self.check("existing finance mechanism produces exact paper metrics",fin["metrics"]["expense_cents"],25)
        self.check("finance remains paper not income",fin["real_income_verified"],False)
        code=direct_contract("developer",{"specification":"function add(a,b) = a + b"})
        candidate=code_artifact(code,"def add(a, b):\n    return a + b")
        self.check("existing arithmetic validator accepts independently supplied candidate",candidate["cases"][0]["result"],-1)
        self.check("candidate not executed as code",candidate["host_code_executed"],False)
        self.check("invalid candidate cannot pass",code_artifact(code,"def add(a,b):\n    return a*b"),None)
        lang=interpret_for_work("Find 2 roofers in Dallas and 2 plumbers in Austin. Do not contact anyone.","scale02_workforce")
        self.check("ILE actually resolves both objectives",len(lang.research_objectives),2)
        self.record_result("mechanism-inventory",{"classification":"component probes only; not claimed ordinary runtime fulfillment",
            "numeric":num,"finance":fin,"supplied_code_validation":candidate,"rendered_report":report,
            "multiobjective_scope":lang.research_objectives,"multiobjective_issues":lang.issues})
        await self.no_model()

    async def endurance(self):
        await self.boot()
        start=(datetime.now(timezone.utc)+timedelta(seconds=4)).replace(microsecond=0).isoformat()
        j=await self.req("POST",S,{"name":"No-model continuous qualification","agent_id":"agent-"+T,"trigger_type":"interval",
             "interval_seconds":2,"max_runs":20,"nominal_start":start,
             "mission_payload":{"goal":"Find 2 plumbers in San Antonio. Do not contact anyone."}},token="endurance",expected=201)
        await self.wait_until(lambda:len(self.repo.tenant_snapshot(T)["occurrences"])>=20,timeout=110)
        await self.actual_idle()
        async def counts():
            r=await self.ledger()
            f=[o for o in r.ledger.observations if o.origin=="independent-fixture-delivery"]
            return r,f
        for _ in range(200):
            result,facts=await counts()
            if len({o.evidence_group for o in facts})==20:break
            await asyncio.sleep(.1)
        st=self.repo.tenant_snapshot(T)
        result,facts=await counts()
        self.record_result("endurance",{"occurrences":len(st["occurrences"]),"command_states":[v["state"] for v in st["commands"].values()],"cash":self.cash(),"verified_groups":len({o.evidence_group for o in facts}),
            "observations":len(result.ledger.observations),"ledger_bytes":len(result.ledger.encode()),"hypotheses":len(result.induction.hypotheses),"truncated":result.induction.truncated,
            "induction_work":result.induction.work_used,"qualification":await self.compare_qualification("plumbing companies")})
        self.check("20 autonomously fulfilled nominal occurrences",len([x for x in st["commands"].values() if x["state"]=="succeeded"]),20)
        self.check("20 distinct independently verified outcomes",len({o.evidence_group for o in facts}),20)
        self.check("no ledger induction truncation across measured workload",result.induction.truncated,False)
        self.check("paper cost exactly 20 native effects",self.cash(),49500)
        self.check("qualification not lost through repeated observations",(await self.compare_qualification("plumbing companies"))["mode"],"qualified")
        await self.no_model()

    async def acquire(self):
        from hashlib import sha256
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding,PrivateFormat,PublicFormat,NoEncryption
        from backend.ile_engine.resources import installation_for
        from backend.ile_engine.ile.linguistic.evolution import bootstrap
        from backend.ile_engine.ile.linguistic.linguistic_resources import DEFAULT
        root=self.path/"resource-root"
        authority=Ed25519PrivateKey.generate();reviewer=Ed25519PrivateKey.generate()
        target=installation_for(T,root)
        target.database.parent.mkdir(parents=True)
        bootstrap(target.database,target.store_id,DEFAULT.read_bytes(),authority.public_key(),reviewer.public_key(),anchor=target.anchor)
        # Private disposable signers are held by the external operator witness, not by the application.
        keys=self.path/"operator-signers";keys.mkdir(mode=0o700)
        for name,key in (("authority",authority),("reviewer",reviewer)):
            k=keys/(name+".pem");k.write_bytes(key.private_bytes(Encoding.PEM,PrivateFormat.PKCS8,NoEncryption()));k.chmod(0o600)
        await self.boot(resource_root=root)
        async def op(*args,expected=0):
            proc=await asyncio.create_subprocess_exec(sys.executable,"-m","backend.ile_engine.resource_operator","--tenant",T,*map(str,args),env=self.api_env,
                stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
            out,err=await proc.communicate()
            with (self.path/"operator.log").open("ab") as f:f.write((" ".join(map(str,args))+"\n").encode()+out+err)
            if expected==0:self.check("operator "+str(args[0])+" outcome",proc.returncode,0)
            elif expected is not None:self.check("operator "+str(args[0])+" rejected",proc.returncode!=0,True)
            return proc.returncode,out
        rows=[]
        try:
            for index,(alias,category,city,heldout) in enumerate([
                ("roofing contractors","roofing companies","Dallas","Austin"),
                ("plumbing contractors","plumbing companies","Houston","San Antonio"),
            ],start=1):
                initial=target.current()
                goal=f"Find 2 {alias} in {city}. Do not contact anyone."
                status,r=await self.query(goal,f"gap-{index}")
                self.check(alias+" cold gap",status,422)
                snap=await self.ledger()
                gap=[x for x in snap.ledger.observations if x.relationship=="reciprocal_expression" and x.object=="unresolved" and x.subject==sha256(goal.encode()).hexdigest()]
                self.check(alias+" host persisted lexical gap",bool(gap),True)
                self.check(alias+" not self-activated after observed gap",target.current().epoch,initial.epoch)
                # A second genuinely new wording/location cannot yet use an unaccepted candidate.
                testgoal=f"Find 3 {alias} in {heldout}. Do not contact anyone."
                status,r=await self.query(testgoal,f"before-{index}");self.check(alias+" held-out remains unresolved before operator",status,422)
                path=self.path/f"source-{index}.txt";path.write_text(goal)
                proposal=self.path/f"proposal-{index}.json";evidence=self.path/f"evidence-{index}.json";sig=self.path/f"review-{index}.sig"
                await op("propose","--operation",gap[-1].context[1],"--source-file",path,"--version",f"0.{index+1}.0","--collective","--output",proposal)
                await op("qualify","--proposal",proposal,"--output",evidence)
                ev=json.loads(evidence.read_text())
                self.check(alias+" collective candidate independently qualified by existing replay",ev["qualified"],True)
                self.check(alias+" qualification not activation",target.current().epoch,initial.epoch)
                await op("review-sign","--proposal",proposal,"--evidence",evidence,"--reviewer-key",keys/"reviewer.pem","--output",sig)
                await op("activate","--proposal",proposal,"--evidence",evidence,"--signature",sig,"--authority-key",keys/"authority.pem")
                current=target.current();self.check(alias+" signed generation advances",current.epoch,initial.epoch+1)
                status,r=await self.query(testgoal,f"after-{index}");self.check(alias+" new held-out work admitted",status,201)
                v=await self.terminal(r["id"]);self.check(alias+" actual held-out work completed",v["status"],"completed")
                a=v["result"]["artifacts"][0];self.check(alias+" learned category exact",a["category"],category)
                self.check(alias+" resource generation consumed",a["generation"],current.digest)
                self.check(alias+" independent three records",len(a["ids"]),3)
                rows.append({"gap":goal,"positive_control_before":testgoal,"before_epoch":initial.epoch,"after_epoch":current.epoch,
                  "digest":current.digest,"qualification_comparisons":len(ev["comparisons"]),"structural_controls":len(ev["candidate_structural_controls"]),
                  "fixed_controls":len(ev["fixed_relation_resource_controls"]),"result":a,"operator_triggered":True})
                self.record_result("resource-acquisition",rows)
            # Untested alias outside frozen semantic adjudication. Distinguish
            # native discovery from qualification and activation, never sign it.
            source="Find 2 electrical contractors in Dallas. Do not contact anyone."
            status,_=await self.query(source,"unlisted-alias");self.check("unlisted alias cold",status,422)
            snap=await self.ledger()
            gaps=[o for o in snap.ledger.observations if o.relationship=="reciprocal_expression" and o.object=="unresolved" and o.subject==sha256(source.encode()).hexdigest()]
            self.check("unlisted alias observed",bool(gaps),True)
            sf=self.path/"unlisted-source.txt";sf.write_text(source)
            pp=self.path/"unlisted-proposal.json";ee=self.path/"unlisted-evidence.json"
            rc,_=await op("propose","--operation",gaps[-1].context[1],"--source-file",sf,"--version","0.4.0","--collective","--output",pp,expected=None)
            qq=None
            if rc==0:qq,_=await op("qualify","--proposal",pp,"--output",ee,expected=None)
            before=target.current().epoch
            self.check("unlisted candidate never activates without reviewer and authority",before,2)
            self.record_result("unlisted-acquisition",{"source":source,"proposal_status":rc,"qualification_status":qq,"qualified":json.loads(ee.read_text()).get("qualified") if ee.exists() else None,"active_epoch":before})
            await self.stop_api();await self.start_api();await self.no_model()
            status,r=await self.query("Find 1 roofing contractors in Fort Worth. Do not contact anyone.","restart-transfer")
            self.check("retained prior acquisition survives second generation and restart",status,201)
            v=await self.terminal(r["id"]);self.check("retained earlier alias fulfills new work",v["status"],"completed")
        finally:
            for k in keys.iterdir():k.unlink()
            keys.rmdir()

async def extras(w,i):
    try:
        if i in (249,250):await w.matrix(i-248)
        elif i==251:await w.learning()
        elif i==252:await w.typed()
        elif i==253:await w.autonomous()
        elif i==254:await w.acquire()
        elif i==255:await w.learning(corrected=True)
        elif i==256:await w.adaptive()
        elif i==257:await w.upgrade()
        elif i==258:await w.mechanism_inventory()
        elif i==259:await w.endurance()
        else:raise ValueError(i)
    finally:await w.halt()

def main():
    with patch.object(base,"PostgresWorld",World),patch.object(base,"extras",extras):return base.main()
if __name__=="__main__":raise SystemExit(main())
