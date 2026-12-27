"""Explicit local operator bridge to the existing paper treasury and governance.
Never runs in application startup, never deploys or permits actual external effects.
"""
import argparse,json,re
from backend.config.settings import settings
from backend.database import session as host
from backend.database.models import Tenant,User,Agent
from backend.database.governance_models import GovernanceAsset,GovernancePolicy,AssetType,AssetStatus,ComplianceStatus,RiskTier,PolicyStatus as DBStatus
from backend.database.repositories.policy_repository import PolicyRepository
from backend.agents.compliance.policy_engine import Policy,PolicyStatus,PolicyAction,ActionType,PolicyCondition,ConditionType,ConditionOperator
from backend.agents.integration.governance_hooks import GovernanceHooks
from backend.core.execution.profile import validate_paper_database
from backend.core.execution.postgres_repository import PostgresRepository
from backend.core.execution.identity import identity,fingerprint
from backend.economy.treasury.paper import PaperTreasury
from sqlalchemy.orm import Session

def provision(tenant,principal,agent,approver=None,*,research_source="fixture"):
    disabled=settings.PAPER_MODEL_MODE=="disabled"
    if (research_source!=settings.PAPER_RESEARCH_SOURCE or research_source not in ("fixture","austin_issued_permits")
        or (research_source!="fixture" and not disabled)
        or (disabled and (settings.PAPER_MODEL_NAME or settings.PAPER_MODEL_URL))
        or (not disabled and not settings.PAPER_MODEL_NAME)):
        raise RuntimeError("Explicit matching paper source and model configuration required")
    model_label="ile-native" if disabled else settings.PAPER_MODEL_NAME
    if (settings.ENVIRONMENT not in ("development","staging") or settings.DEBUG
        or settings.CANONICAL_RUNTIME_MODE!="paper" or tenant not in settings.CANONICAL_TENANTS
        or any(not re.fullmatch(r"[A-Za-z0-9_-]{1,50}",v)
            for v in (tenant,principal,agent,*([approver] if approver else [])))
        or approver==principal):
        raise RuntimeError("Explicit isolated paper tenant and distinct optional approver required")
    validate_paper_database(host.engine)
    repo=PostgresRepository(host.engine,None,[tenant])
    roles={principal:2}
    if approver:roles[approver]=4
    cfg={"mode":"fixture","actor":agent,"authorities":roles,"operations":["fixture_read_only","coordinate"],
         "max_offer_liability_cents":800,"max_total_liability_cents":1200,
         "workforce_role_capacity":{"researcher":2,"analyst":1,"writer":1,"reviewer":1}}
    if research_source!="fixture":
        cfg["operations"]=["public_source_read","coordinate"]
        cfg["paper_research_source"]=research_source
    policy_id="paper-"+fingerprint([tenant,agent])[:24]
    policy=Policy(policy_id,"Scoped paper research","Paper research/report only",PolicyStatus.ACTIVE,
        [PolicyCondition(ConditionType.ASSET_TYPE,ConditionOperator.EQUALS,"asset_type","agent")],
        [PolicyAction(ActionType.ALLOW,{})],applies_to=["agent"],created_by=principal,updated_by=principal)
    policy_rules=policy.to_dict()
    def semantic_rules(rules):
        return {k:v for k,v in rules.items() if k not in ("created_at","updated_at")}
    def initialize(state):
        conn=repo._active_connection.get()
        with Session(bind=conn,join_transaction_mode="rollback_only") as db:
            GovernanceHooks.lock_authority(db,tenant)
            org=db.get(Tenant,tenant)
            if not org or not org.is_active:return None
            for who in roles:
                if not db.query(User).filter_by(id=who,tenant_id=tenant,is_active=True).first():return None
            old=(org.settings or {}).get("fixture_governance")
            existing=db.get(Agent,agent);asset=db.get(GovernanceAsset,agent);pol=db.get(GovernancePolicy,policy_id)
            book=state["books"].get(identity(tenant,"paper:USD"))
            if old is not None or book is not None:
                # Replay is read-only and only succeeds for the exact scoped setup.
                if (old==cfg and book and book.get("mode")=="paper" and book.get("floor")==1000
                    and existing and existing.tenant_id==tenant and existing.model==model_label
                    and asset and asset.tenant_id==tenant and asset.owner_id==principal
                    and pol and pol.tenant_id==tenant and pol.status==DBStatus.ACTIVE
                    and semantic_rules(pol.rules)==semantic_rules(policy_rules)):
                    return "already-configured"
                return None
            if (state["commands"] or any(state[k] for k in ("journals","reservations","schedules"))
                or asset or pol or db.query(GovernancePolicy).filter_by(tenant_id=tenant).count()
                or existing):return None
            db.add(Agent(id=agent,tenant_id=tenant,name="Paper research owner",type="researcher",model=model_label,status="idle",temperature=0))
            db.add(GovernanceAsset(id=agent,name="Scoped paper research actor",asset_type=AssetType.AGENT,
                status=AssetStatus.ACTIVE,owner_id=principal,tenant_id=tenant,risk_tier=RiskTier.LIMITED,risk_score=0.2,
                compliance_status=ComplianceStatus.COMPLIANT,version="paper-v1"))
            org.settings={**(org.settings or {}),"fixture_governance":cfg}
            db.flush()
            PolicyRepository(db).create_policy(policy_id,policy.name,tenant,principal,policy_rules,
                    status=DBStatus.ACTIVE,applies_to=["agent"],commit=False)
            db.flush()
            if not PaperTreasury.genesis(state,tenant,1000):return None
            return "configured"
    result=repo.transact(initialize,scope=("paper",tenant))
    if result is None:raise RuntimeError("Paper tenant not empty, conflicting authority, or invalid principal")
    return {"status":result,"tenant":tenant,"agent":agent,"mode":"paper","scope":"research/report only","real_money":False,
            "research_source":research_source,"model_mode":settings.PAPER_MODEL_MODE}

def delegate_public_website_read(tenant,principal,agent,*,documents=False):
    """Explicit one-time authorization at the existing tenant governance owner.

    Never reinitialize or alter the treasury, actor, historical work or provider
    receipts. This is a local operator action, not a web endpoint.
    """
    if (settings.ENVIRONMENT not in ("development","staging") or settings.DEBUG
        or settings.CANONICAL_RUNTIME_MODE!="paper" or settings.PAPER_MODEL_MODE!="disabled"
        or settings.PAPER_RESEARCH_SOURCE!="austin_issued_permits"
        or not settings.PAPER_PUBLIC_WEBSITE_READ or (documents and not settings.PAPER_PUBLIC_DOCUMENT_READ)
        or tenant not in settings.CANONICAL_TENANTS
        or settings.PAPER_MODEL_NAME or settings.PAPER_MODEL_URL):
        raise RuntimeError("Explicit restricted public website configuration required")
    validate_paper_database(host.engine)
    repo=PostgresRepository(host.engine,None,[tenant])
    def grant(state):
        conn=repo._active_connection.get()
        with Session(bind=conn,join_transaction_mode="rollback_only") as db:
            GovernanceHooks.lock_authority(db,tenant)
            org=db.get(Tenant,tenant); user=db.get(User,principal)
            worker=db.get(Agent,agent); asset=db.get(GovernanceAsset,agent)
            cfg=(org.settings or {}).get("fixture_governance",{}) if org else {}
            if (not org or not org.is_active or not user or not user.is_active or user.tenant_id!=tenant
                or not worker or worker.tenant_id!=tenant or not asset or asset.tenant_id!=tenant
                or asset.owner_id!=principal or asset.status!=AssetStatus.ACTIVE
                or cfg.get("actor")!=agent or cfg.get("authorities",{}).get(principal,0)<2
                or cfg.get("paper_research_source")!="austin_issued_permits"
                or "public_source_read" not in cfg.get("operations",[])
                or identity(tenant,"paper:USD") not in state["books"]):return None
            extension={"paper_public_website_read":True}
            if documents:extension["paper_public_document_read"]=True
            if all(cfg.get(k) is True for k in extension):return "already-delegated"
            org.settings={**(org.settings or {}),"fixture_governance":{**cfg,**extension}}
            db.flush()
            return "delegated"
    result=repo.transact(grant,scope=("paper",tenant))
    if result is None:raise RuntimeError("Public website authority is outside this operator's existing tenant scope")
    scope = "public HTTPS document text and homepage service research" if documents else "public HTTPS homepage service research"
    return {"status":result,"tenant":tenant,"scope":scope+"; no contact, form submission or payment"}

def main():
    p=argparse.ArgumentParser();p.add_argument("--tenant",required=True);p.add_argument("--principal",required=True)
    p.add_argument("--agent",required=True);p.add_argument("--approver");p.add_argument("--confirm-paper-only",action="store_true")
    p.add_argument("--research-source",choices=("fixture","austin_issued_permits"),default="fixture")
    p.add_argument("--confirm-public-read-only",action="store_true")
    p.add_argument("--delegate-public-website-read",action="store_true")
    p.add_argument("--delegate-public-document-read",action="store_true")
    a=p.parse_args()
    if not a.confirm_paper_only:p.error("Explicit --confirm-paper-only required")
    if a.research_source!="fixture" and not a.confirm_public_read_only:p.error("Explicit --confirm-public-read-only required")
    if a.delegate_public_website_read or a.delegate_public_document_read:
        if not a.confirm_public_read_only:p.error("Explicit public read-only confirmation required")
        print(json.dumps(delegate_public_website_read(a.tenant,a.principal,a.agent,documents=a.delegate_public_document_read)))
    else:print(json.dumps(provision(a.tenant,a.principal,a.agent,a.approver,research_source=a.research_source)))
if __name__=="__main__":main()
