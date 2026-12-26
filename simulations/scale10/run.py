"""Core convergence and PostgreSQL authority/receipt hardening; fixture only."""
from simulations.scale02 import scope
from simulations.scale09 import run as prior
from simulations.scale04 import run as base
from simulations.scale02.run import T,B,U,V,W,GOAL,OTHER,M,S
from simulations.scale06.run import R,C as CAMPAIGNS
from backend.database.session import SessionLocal
from backend.database.models import Tenant,User,Token,Agent,Mission,ScheduledJob
from backend.database.governance_models import GovernanceAsset,AssetType,AssetStatus,ComplianceStatus,RiskTier,GovernanceApproval,GovernanceAuditEvent,GovernancePolicy,PolicyStatus as DBStatus
from backend.database.repositories.policy_repository import PolicyRepository
from backend.agents.compliance.policy_engine import Policy,PolicyStatus,PolicyAction,PolicyCondition,ConditionType,ConditionOperator,ActionType
from backend.api.routes import auth
from backend.core.execution.identity import fingerprint,identity
from backend.agents.implementations.researcher_agent import ResearcherAgent
from backend.economy.resource_marketplace import ResourceMarketplace
from sqlalchemy import text
from unittest.mock import patch
from datetime import datetime
import asyncio,json,time
from pathlib import Path
import psycopg2
P="/api/v1/policies"
AP="/api/v1/approval/requests/"
RP="/api/v1/risk/approvals/"
X="user-a3"

class UnifiedWorld(prior.NativeWorld):
    def add_admin(self):
        with SessionLocal() as db:
            org=db.get(Tenant,T)
            cfg=dict(org.settings["fixture_governance"])
            cfg["authorities"]={**cfg["authorities"],X:3}
            org.settings={**org.settings,"fixture_governance":cfg}
            db.add(User(id=X,name=X,email=X+"@example.invalid",password_hash="fixture",tenant_id=T))
            db.commit()
            token,exp=auth.create_access_token(X,T)
            db.add(Token(token=token,token_type="access",user_id=X,expires_at=exp))
            self.tokens[X]=token;db.commit()

    def rejected_sql(self,sql,params):
        try:
            with self.sync.begin() as conn:
                self.repo.scoped(conn,T)
                conn.execute(text(sql),params)
        except Exception as exc:
            origin=getattr(exc,"orig",exc)
            code=getattr(origin,"pgcode",None) or getattr(origin,"sqlstate",None)
            self.check("raw database denied prohibited write (permission or invariant)",code in ("42501","P0001"),True)
            return code
        raise AssertionError("raw mutation unexpectedly succeeded:"+sql)

    def proposal(self,creator=X):
        return {"name":"Exact fixture restriction","description":"Owner test","created_by":creator,
                "conditions":[{"condition_type":"metadata_field","operator":"equals","field":"operation.operation","value":"fixture_read_only"}],
                "actions":[{"action_type":"deny","parameters":{"reason":"reviewed restriction"}}],"applies_to":["agent"]}

async def scenario(w,i):
    ck=w.check
    if i==103:
        w.add_admin();await w.boot()
        await w.req("POST",P,w.proposal(creator=U),user=U,expected=403)
        await w.req("POST",P,w.proposal(creator=W),user=X,expected=403)
        draft=await w.req("POST",P,w.proposal(),user=X)
        pid=draft["policy_id"];ck("native policy draft exists",draft["status"],"draft")
        await w.req("GET",P+"/"+pid,user=V,expected=404)
        listed=await w.req("GET",P,user=W)
        ck("list uses existing durable policy row",pid in [x["policy_id"] for x in listed["policies"]],True)
        await w.req("POST",P+"/"+pid+"/activate?activated_by="+X+"&revision="+draft["revision"],user=X,expected=403)
        await w.req("POST",P+"/"+pid+"/activate?activated_by="+W+"&revision=stale",user=W,expected=409)
        active=await w.req("POST",P+"/"+pid+"/activate?activated_by="+W+"&revision="+draft["revision"],user=W)
        ck("independent reviewer activated exact revision",active["storage_status"],"active")
        denial=await w.submit(expected=403)
        ck("persisted restriction consumed by native admission",denial["detail"]["governance"]["reason"],"reviewed restriction")
        ck("no work under restriction",w.count(),0)
        inactive=await w.req("POST",P+"/"+pid+"/deactivate?deactivated_by="+W+"&revision="+active["revision"],user=W)
        ck("deactivation consistent existing persisted policy",inactive["storage_status"],"inactive")
        h=await w.req("GET",P+"/"+pid+"/history",user=W)
        ck("one audit history creation/activation/deactivation",[x["action"] for x in h["history"]],["create","activate","deactivate"])
        b=await w.submit(token="revised");await w.drain();await w.completed(b["id"])
        ck("one actual effect after authorized policy change",len(w.calls),1)
    elif i==104:
        w.set_risk(RiskTier.HIGH);await w.boot(held=True)
        pending=(await w.submit(expected=409))["detail"]["governance"];aid=pending["approval_id"]
        w.rejected_sql("UPDATE governance_approvals SET context='{}'::json WHERE id=:id",{"id":aid})
        risk=await w.req("GET",RP+aid,user=W)
        ck("both native approval views same id",risk["request_id"],aid)
        listed=await w.req("GET",AP.rstrip("/"),user=W)
        ck("tool approval API same durable row",listed["requests"][0]["id"],aid)
        await w.req("POST",RP+aid+"/approve",{"approver_id":W},user=U,expected=403)
        a=await w.req("POST",RP+aid+"/approve",{"approver_id":W},user=W)
        ck("risk alias commits same approval",a["state"],"approved")
        c=await w.submit()
        retired=await w.req("DELETE",AP+aid,user=W)
        ck("revocation state retained",retired["status"],"expired")
        ck("risk read sees same revocation",(await w.req("GET",RP+aid,user=W))["state"],"expired")
        key=w.key(c["id"])
        ck("direct lifecycle claim cannot bypass revocation",w.rt.life.claim(key,T,"bypass"),None)
        await w.req("POST",M+"/"+c["id"]+"/cancel")
        pending=(await w.submit(token="new",expected=409))["detail"]["governance"]
        ck("new operation receives separate pending record",pending["approval_id"]!=aid,True)
        await w.req("POST",AP+pending["approval_id"]+"/approve",{"approved_by":W},user=W)
        c=await w.submit(token="new")
        w.wake.set();await w.drain();await w.completed(c["id"])
        ck("one effect across two approvals/revocation",len(w.calls),1)
    elif i==105:
        with SessionLocal() as db:
            db.add(Agent(id="other-actor",tenant_id=T,name="Other actor",type="researcher",model="fixture",status="idle"))
            db.add(GovernanceAsset(id="other-actor",name="Other actor",asset_type=AssetType.AGENT,status=AssetStatus.ACTIVE,
                                  owner_id=U,tenant_id=T,risk_tier=RiskTier.LIMITED,risk_score=.1,compliance_status=ComplianceStatus.COMPLIANT))
            db.commit()
        await w.boot(held=True)
        response=await w.req("POST",M,{"objective":GOAL,"agent_id":"other-actor"},expected=403)
        ck("tenant membership is not delegation",response["detail"]["governance"]["reason"],"actor outside explicitly delegated scope")
        a=await w.submit();key=w.key(a["id"])
        w.rejected_sql("UPDATE execution_records SET body=jsonb_set(body,'{principal}',to_jsonb(CAST(:p AS text))) WHERE bucket='commands' AND id=:id",{"p":W,"id":key})
        w.rejected_sql("UPDATE execution_records SET body=jsonb_set(body,'{authorized}',to_jsonb(99999)) WHERE bucket='reservations' AND id=:id",{"id":key})
        w.rejected_sql("DELETE FROM governance_audit_events WHERE tenant_id=:tenant",{"tenant":T})
        w.rejected_sql("UPDATE event_store SET data='{}' WHERE event_id IS NOT NULL",{})
        w.rejected_sql("UPDATE missions SET status='completed' WHERE tenant_id=:tenant",{"tenant":T})
        w.rejected_sql("DELETE FROM scheduled_jobs WHERE tenant_id=:tenant",{"tenant":T})
        ck("original authorized principal unchanged",w.repo.tenant_snapshot(T)["commands"][key]["principal"],U)
        w.wake.set();await w.drain();await w.completed(a["id"])
        ck("one actual effect after denied tampering",len(w.calls),1)
        w.rejected_sql("UPDATE execution_records SET body=jsonb_set(body,'{state}',to_jsonb(CAST(:state AS text))) WHERE bucket='commands' AND id=:id",{"state":"queued","id":key})
    elif i==106:
        await w.boot(held=True)
        a=await w.submit()
        orig=ResearcherAgent._execute_tool_with_compliance
        injected=False
        async def revoke(agent,*args,**kwargs):
            nonlocal injected
            if not injected:
                injected=True
                w.add_policy("between-intent-and-tool",ActionType.DENY)
            return await orig(agent,*args,**kwargs)
        with patch.object(ResearcherAgent,"_execute_tool_with_compliance",revoke):
            await w.one(a["id"])
        ck("independent revocation injected at actual tool boundary",injected,True)
        ck("revocation after effect intent blocks actual provider invocation",len(w.calls),0)
        w.repo.now=20;await w.one(a["id"])
        row=w.repo.tenant_snapshot(T)["commands"][w.key(a["id"])]
        ck("unknown effect held for reconciliation",row["state"],"reconciliation_required")
        ck("no invented provider fulfillment",len(w.repo.tenant_snapshot(T)["receipts"]),0)
        ck("no unsupported retained capability",await w.rt.observer.supports(T,"researcher","roofing companies"),False)
    elif i==107:
        # Exercise the real unconfigured native application, not a fake router.
        from backend.main import create_application
        from backend.core.scheduler.scheduler_service import SchedulerService
        from backend.orchestration.workforce_coordinator import WorkforceCoordinator
        import httpx
        app=create_application()
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://fixture.invalid") as client:
                for method,url,body in [("GET","/health",None),("POST",M,{"objective":GOAL,"agent_id":"agent-"+T}),
                                        ("POST","/api/v1/economy/top-up?amount=10",None),("POST",R+"/run-deal-saga",{}),
                                        ("POST","/api/v1/scheduler/jobs",{})]:
                    response=await client.request(method,url,json=body,headers={"Authorization":"Bearer "+w.tokens[U]})
                    ck("unconfigured root has no alternate authority "+url,response.status_code,503)
                unknown=await client.get("/api/v1/nonexistent")
                ck("unknown route remains a real 404",unknown.status_code,404)
            ck("no unconfigured scheduler started",hasattr(app.state,"scheduler_service"),False)
        legacy=SchedulerService(w.sessions,None,None)
        try:await legacy.start()
        except RuntimeError:ck("legacy scheduler start retired",True,True)
        else:raise AssertionError("legacy start")
        coordinator=WorkforceCoordinator(None,None,None,None)
        try:await coordinator.run("old",GOAL,T,U)
        except RuntimeError:ck("legacy direct workforce execution retired",True,True)
        else:raise AssertionError("legacy execution")
        await w.boot()
        a=await w.submit();await w.drain();await w.completed(a["id"])
        ck("one configured core performs work",len(w.calls),1)
    elif i==108:
        await w.boot(held=True)
        a=await w.submit()
        await w.one(a["id"],fault="after_provider")
        ck("provider effect externally observed before loss of ack",len(w.calls),1)
        ck("runtime receipt not yet committed",len(w.repo.tenant_snapshot(T)["receipts"]),0)
        w.add_policy("revoked-after-provider",ActionType.DENY)
        w.repo.now=20
        # Existing reconciliation checks independent receipt and completes
        # prior effect without asking permission to reissue it.
        await w.one(a["id"]);await w.one(a["id"])
        await w.completed(a["id"])
        ck("revocation does not erase obligation or duplicate effect",len(w.calls),1)
        ck("actual cost recognized once after reconciliation",w.cash(),49975)
    elif i==109:
        await w.boot()
        balances=await w.req("GET","/api/v1/economy/balance")
        ck("existing host credit balance displayed",balances[0]["balance"],1000.0)
        await w.req("POST","/api/v1/economy/top-up?amount=500",expected=409)
        await w.req("GET","/api/v1/economy/transactions",expected=503)
        async def illegal_credit(*args,**kwargs):raise AssertionError("legacy virtual credit mutation")
        with patch.object(ResourceMarketplace,"charge",illegal_credit),patch.object(ResourceMarketplace,"reward",illegal_credit):
            a=await w.submit();await w.drain();await w.completed(a["id"])
        ck("paper performer never independently charges/rewards credits",(await w.req("GET","/api/v1/economy/balance"))[0]["balance"],1000.0)
        ck("only independently verified paper charge",w.cash(),49975)
    elif i==110:
        await w.boot(held=True)
        a=await w.submit();key=w.key(a["id"])
        pol=Policy("atomic-denial","atomic-denial","fixture revision",PolicyStatus.ACTIVE,
            [PolicyCondition(ConditionType.ASSET_TYPE,ConditionOperator.EQUALS,"asset_type","agent")],
            [PolicyAction(ActionType.DENY,{"reason":"revoked before claim committed"})],applies_to=["agent"])
        conn=psycopg2.connect(w.services.postgres(w.database))
        c=conn.cursor()
        c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",("nested.governance:"+T,))
        task=asyncio.create_task(asyncio.to_thread(w.rt.life.claim,key,T,"atomic-racer"))
        async def witness():
            for _ in range(80):
                if task.done():raise AssertionError("claim did not wait on governance lock")
                with psycopg2.connect(w.services.postgres(w.database)) as inspect:
                    with inspect.cursor() as ic:
                        ic.execute("SELECT count(*) FROM pg_locks WHERE locktype='advisory' AND NOT granted AND database=(SELECT oid FROM pg_database WHERE datname=current_database())")
                        if ic.fetchone()[0]>0:return True
                await asyncio.sleep(.025)
            return False
        try:
            ck("actual PostgreSQL claim waits for native authority transaction",await witness(),True)
            c.execute("INSERT INTO governance_policies(id,name,description,status,priority,applies_to,rules,conditions,actions,created_by,tenant_id,created_at,updated_at) VALUES(%s,%s,%s,'active',0,%s,%s,%s,%s,%s,%s,now(),now())",
                      (pol.policy_id,pol.name,pol.description,json.dumps(["agent"]),json.dumps(pol.to_dict()),"[]","[]",U,T))
            conn.commit()
        finally:conn.close()
        ck("serialized revalidation refuses claim after policy change",await asyncio.wait_for(task,12),None)
        ck("no effect or duplicate accepted lifecycle",len(w.calls),0)
    elif i==111:
        await w.boot()
        offer,body=await w.economic_offer("one-verified-contract",1000,train=True)
        result,_=await w.execute_offer(offer,body)
        ck("real fixture settlement recognized",result["recognized_revenue_cents"],1000)
        # Independently supplied old commercial record with a claimed paid flag
        # cannot alter the canonical paper book or assert real received funds.
        from backend.database.models import Opportunity,Deal
        with SessionLocal() as db:
            db.add(Opportunity(id="old-opp",tenant_id=T,lead_id=offer.lead_id,name="Historical claim",status="closed_won"))
            db.commit()
            db.add(Deal(id="old-deal",tenant_id=T,opportunity_id="old-opp",lead_id=offer.lead_id,value=99999,
                        payment_status="paid"))
            db.commit()
        dashboard=await w.req("GET",R+"/dashboard")
        ck("legacy paid claim cannot mint actual income",dashboard["total_revenue"],0.0)
        ck("actual revenue marked unverified for paper profile",dashboard["real_revenue_verified"],False)
        ck("existing dashboard consumes canonical paper book",dashboard["paper"]["tenant_recognized_revenue_cents"],1000)
        ck("historical claim did not mutate book",w.cash(),50800)
        perf=await w.req("GET","/api/v1/performance/agents/agent-"+T)
        meta=await w.req("GET","/api/v1/meta-learning/performance/agent-"+T)
        ck("existing performance and meta-learning readers share verified projection",perf,meta)
        ck("real verified report child outcomes appear in performance",perf["successful_missions"],8)
        ck("no invented duration",perf["average_duration_seconds"],None)
    else:raise ValueError(i)

async def extras(w,i):
    if i<=102:
        return await prior.extras(w,i)
    try:await scenario(w,i)
    finally:await w.halt()

def main():
    with patch.object(base,"PostgresWorld",UnifiedWorld),patch.object(base,"extras",extras):
        return base.main()
if __name__=="__main__":raise SystemExit(main())
