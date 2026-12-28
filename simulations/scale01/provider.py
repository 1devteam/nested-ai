"""Independent disposable provider fixture database. Never reads host state or signs grants.
No network, paid effect, real customers or live provider credentials.
"""

from __future__ import annotations
import json, sqlite3
from pathlib import Path
from contextlib import closing
from backend.core.execution.contracts import ProviderReceipt
from backend.core.execution.lifecycle import canonical, fingerprint


class FixtureProvider:
    fixture_only = True
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS receipts(tenant TEXT NOT NULL,rid TEXT NOT NULL,command TEXT NOT NULL,effect TEXT NOT NULL,body TEXT NOT NULL,artifact TEXT NOT NULL,PRIMARY KEY(tenant,rid),UNIQUE(tenant,command,effect))"
            )
            c.execute(
                "CREATE TABLE IF NOT EXISTS payments(tenant TEXT NOT NULL,rid TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(tenant,rid))"
            )
            c.execute(
                "CREATE TABLE IF NOT EXISTS customer_acceptance(tenant TEXT NOT NULL,contract TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(tenant,contract))"
            )
            c.execute(
                "CREATE TABLE IF NOT EXISTS inventory(tenant TEXT NOT NULL,id TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(tenant,id))"
            )
            c.execute(
                "CREATE TABLE IF NOT EXISTS opportunities(tenant TEXT NOT NULL,id TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(tenant,id))"
            )
            c.execute("CREATE TABLE IF NOT EXISTS fixture_posts(tenant TEXT NOT NULL,post_id TEXT NOT NULL,campaign TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(tenant,post_id),UNIQUE(tenant,campaign))")
            c.execute("CREATE TABLE IF NOT EXISTS fixture_removals(tenant TEXT NOT NULL,post_id TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(tenant,post_id))")
            c.execute("CREATE TABLE IF NOT EXISTS market_slots(tenant TEXT NOT NULL,market TEXT NOT NULL,slot TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(tenant,market,slot))")
            c.execute("CREATE TABLE IF NOT EXISTS demand_responses(tenant TEXT NOT NULL,id TEXT NOT NULL,agreed integer NOT NULL,PRIMARY KEY(tenant,id))")
            c.execute("CREATE TABLE IF NOT EXISTS market_revisions(tenant TEXT NOT NULL,market TEXT NOT NULL,slot TEXT NOT NULL,version integer NOT NULL,body TEXT NOT NULL,PRIMARY KEY(tenant,market,slot,version))")
            c.execute("CREATE TABLE IF NOT EXISTS financial_closures(tenant TEXT NOT NULL,contract TEXT NOT NULL,id TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(tenant,contract,id))")
            for t in ("market_revisions","financial_closures","demand_responses","market_slots","receipts", "payments", "customer_acceptance", "inventory", "opportunities","fixture_posts","fixture_removals"):
                c.execute(
                    f"CREATE TRIGGER IF NOT EXISTS {t}_no_update BEFORE UPDATE ON {t} BEGIN SELECT RAISE(ABORT,'immutable fixture receipt'); END"
                )
                c.execute(
                    f"CREATE TRIGGER IF NOT EXISTS {t}_no_delete BEFORE DELETE ON {t} BEGIN SELECT RAISE(ABORT,'immutable fixture receipt'); END"
                )
            c.commit()

    def connect(self):
        return sqlite3.connect(self.path, timeout=15)

    def issue(
        self,
        tenant,
        principal,
        command,
        generation,
        effect,
        payload,
        result,
        cost=0,
        outcome="SUCCESS",
        *, commit_effect=None,
    ):
        """Record actual synthetic provider output once, even if acknowledgement is lost."""
        rid = "fixture:" + fingerprint([tenant, command, effect])
        artifact = fingerprint(result)
        receipt = ProviderReceipt(
            tenant,
            principal,
            command,
            effect,
            generation,
            fingerprint(payload),
            outcome,
            artifact,
            cost,
            rid,
            artifact,
        )
        receipt.validate_shape()
        with closing(self.connect()) as c:
            c.execute("BEGIN IMMEDIATE")
            old = c.execute(
                "SELECT body,artifact FROM receipts WHERE tenant=? AND rid=?", (tenant, rid)
            ).fetchone()
            if old:
                if old != (canonical(vars(receipt)), canonical(result)):
                    raise ValueError("conflicting provider replay")
            else:
                if commit_effect is not None:commit_effect(c)
                c.execute(
                    "INSERT INTO receipts VALUES(?,?,?,?,?,?)",
                    (tenant, rid, command, effect, canonical(vars(receipt)), canonical(result)),
                )
            c.commit()
        return receipt

    def read(self, tenant, rid):
        with closing(self.connect()) as c:
            row = c.execute(
                "SELECT body,artifact FROM receipts WHERE tenant=? AND rid=?", (tenant, rid)
            ).fetchone()
        if row is None:
            return None
        p = ProviderReceipt(**json.loads(row[0]))
        p.validate_shape()
        if (
            p.tenant != tenant
            or p.provider_id != rid
            or fingerprint(json.loads(row[1])) != p.artifact
            or p.result_digest != p.artifact
        ):
            return None
        return p

    def artifact(self, tenant, rid):
        if self.read(tenant, rid) is None:
            return None
        with closing(self.connect()) as c:
            return json.loads(
                c.execute(
                    "SELECT artifact FROM receipts WHERE tenant=? AND rid=?", (tenant, rid)
                ).fetchone()[0]
            )

    def accept(self, tenant, contract, command, artifact, amount, *, status="ACCEPTED"):
        value = {
            "tenant": tenant,
            "contract": contract,
            "command": command,
            "artifact": artifact,
            "amount_cents": amount,
            "status": status,
        }
        with closing(self.connect()) as c:
            c.execute(
                "INSERT INTO customer_acceptance VALUES(?,?,?)",
                (tenant, contract, canonical(value)),
            )
            c.commit()
        return fingerprint(value)

    def acceptance(self, tenant, contract):
        with closing(self.connect()) as c:
            v = c.execute(
                "SELECT body FROM customer_acceptance WHERE tenant=? AND contract=?",
                (tenant, contract),
            ).fetchone()
        return json.loads(v[0]) if v else None

    def pay(self, tenant, contract, acceptance, amount):
        rid = "payment:" + fingerprint([tenant, contract])
        value = {
            "tenant": tenant,
            "contract": contract,
            "acceptance": acceptance,
            "amount_cents": amount,
            "book": "paper:USD",
            "provider_id": rid,
            "status": "SETTLED",
        }
        with closing(self.connect()) as c:
            c.execute("INSERT INTO payments VALUES(?,?,?)", (tenant, rid, canonical(value)))
            c.commit()
        return rid

    def payment(self, tenant, rid):
        with closing(self.connect()) as c:
            v = c.execute(
                "SELECT body FROM payments WHERE tenant=? AND rid=?", (tenant, rid)
            ).fetchone()
        return json.loads(v[0]) if v else None

    def seed_records(self, tenant, rows):
        with closing(self.connect()) as c:
            for row in rows:
                c.execute(
                    "INSERT INTO inventory VALUES(?,?,?)", (tenant, row["id"], canonical(row))
                )
            c.commit()

    def records(self, tenant):
        with closing(self.connect()) as c:
            return [
                json.loads(x[0])
                for x in c.execute(
                    "SELECT body FROM inventory WHERE tenant=? ORDER BY id", (tenant,)
                )
            ]

    def record(self, tenant, rid):
        with closing(self.connect()) as c:
            row = c.execute(
                "SELECT body FROM inventory WHERE tenant=? AND id=?", (tenant, rid)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def offers(self, offers):
        from backend.economy.treasury.allocation import opportunity_terms

        with closing(self.connect()) as c:
            for offer in offers:
                c.execute(
                    "INSERT INTO opportunities VALUES(?,?,?)",
                    (offer.tenant, offer.identity, canonical(opportunity_terms(offer))),
                )
            c.commit()

    def opportunity(self, tenant, oid):
        with closing(self.connect()) as c:
            v = c.execute(
                "SELECT body FROM opportunities WHERE tenant=? AND id=?", (tenant, oid)
            ).fetchone()
        return json.loads(v[0]) if v else None


    def fixture_post(self,tenant,post_id):
        with closing(self.connect()) as c:
            r=c.execute("SELECT body FROM fixture_posts WHERE tenant=? AND post_id=?",(tenant,post_id)).fetchone()
            return json.loads(r[0]) if r else None

    def fixture_removal(self,tenant,post_id):
        with closing(self.connect()) as c:
            r=c.execute("SELECT body FROM fixture_removals WHERE tenant=? AND post_id=?",(tenant,post_id)).fetchone()
            return json.loads(r[0]) if r else None

    def publish_fixture(self,tenant,principal,command,generation,payload,text):
        if (payload.get("fixture_only") is not True or payload["platform"] not in ("twitter","reddit","linkedin")
            or fingerprint(text)!=payload["content_digest"]):raise ValueError("unbound fixture publication")
        from backend.core.execution.campaign_contract import expected_post
        result=expected_post(payload,text,tenant)
        def effect(c):
            c.execute("INSERT INTO fixture_posts VALUES(?,?,?,?)",
                      (tenant,result["post_id"],payload["campaign"],canonical(result)))
        return self.issue(tenant,principal,command,generation,"work",payload,result,25,commit_effect=effect)

    def remove_fixture(self,tenant,principal,command,generation,payload,post):
        if self.fixture_post(tenant,post["post_id"])!=post:raise ValueError("original fixture post unavailable")
        result={"ok":True,"kind":"fixture_removal","post_id":post["post_id"],"original_digest":fingerprint(post),
                "simulated":True,"external":False}
        def effect(c):
            c.execute("INSERT INTO fixture_removals VALUES(?,?,?)",(tenant,post["post_id"],canonical(result)))
        return self.issue(tenant,principal,command,generation,"compensate",payload,result,0,commit_effect=effect)


    def seed_market(self,tenant,principal,market,slot,offers):
        value={"tenant":tenant,"principal":principal,"market":market,"slot":slot,"offers":offers}
        with closing(self.connect()) as c:
            c.execute("INSERT INTO market_slots VALUES(?,?,?,?)",(tenant,market,slot,canonical(value)))
            c.commit()

    def revise_market(self,tenant,principal,market,slot,offers):
        """Independent changing market feed; retain all prior observations."""
        value={"tenant":tenant,"principal":principal,"market":market,"slot":slot,"offers":offers}
        with closing(self.connect()) as c:
            c.execute("BEGIN IMMEDIATE")
            old=c.execute("SELECT body FROM market_slots WHERE tenant=? AND market=? AND slot=?",(tenant,market,slot)).fetchone()
            if not old or json.loads(old[0])["principal"]!=principal:raise ValueError("market origin scope mismatch")
            latest=c.execute("SELECT COALESCE(MAX(version),0) FROM market_revisions WHERE tenant=? AND market=? AND slot=?",(tenant,market,slot)).fetchone()[0]
            c.execute("INSERT INTO market_revisions VALUES(?,?,?,?,?)",(tenant,market,slot,latest+1,canonical(value)));c.commit()
    def market_slot(self,tenant,market,slot):
        with closing(self.connect()) as c:
            row=c.execute("SELECT body FROM market_revisions WHERE tenant=? AND market=? AND slot=? ORDER BY version DESC LIMIT 1",(tenant,market,slot)).fetchone()
            if not row:row=c.execute("SELECT body FROM market_slots WHERE tenant=? AND market=? AND slot=?",(tenant,market,slot)).fetchone()
        return json.loads(row[0]) if row else None

    def payment_for_contract(self,tenant,contract):
        with closing(self.connect()) as c:
            rows=[json.loads(x[0]) for x in c.execute("SELECT body FROM payments WHERE tenant=?",(tenant,))]
        matched=[p for p in rows if p["contract"]==contract]
        if len(matched)>1:raise ValueError("Conflicting fixture payment inventory")
        return matched[0] if matched else None


    def seed_demand(self,raw,*,agreed):
        with closing(self.connect()) as c:
            c.execute("INSERT INTO opportunities VALUES(?,?,?)",(raw["tenant"],raw["identity"],canonical(raw)))
            c.execute("INSERT INTO demand_responses VALUES(?,?,?)",(raw["tenant"],raw["identity"],int(agreed)))
            c.commit()

    def submit_fixture_offer(self,tenant,principal,command,generation,payload,draft):
        from backend.economy.treasury.allocation import ReportOffer, opportunity_terms
        raw=self.opportunity(tenant,draft["demand"])
        if not raw or raw["principal"]!=principal or fingerprint(raw)!=draft["terms_digest"]:
            raise ValueError("fixture demand mismatch")
        with closing(self.connect()) as c:
            v=c.execute("SELECT agreed FROM demand_responses WHERE tenant=? AND id=?",(tenant,draft["demand"])).fetchone()
        if v is None:raise ValueError("independent response unavailable")
        offer_id="offer:"+fingerprint([tenant,principal,draft["demand"],payload["quote_digest"]]) if v[0] else None
        result={"ok":True,"kind":"offer_response","status":"AGREED" if v[0] else "DECLINED",
                "demand":draft["demand"],"quote_digest":payload["quote_digest"],"offer":offer_id,"fixture_only":True}
        def commit(c):
            if offer_id:
                offer=ReportOffer(offer_id,tenant,"artifact:review","reviewer",draft["price_cents"],
                         draft["max_liability_cents"],draft["expiry"],principal,draft["lead_id"],
                         draft["workforce_id"],fingerprint(draft["goal"]),"paper:USD")
                c.execute("INSERT INTO opportunities VALUES(?,?,?)",(tenant,offer_id,canonical(opportunity_terms(offer))))
        return self.issue(tenant,principal,command,generation,"work",payload,result,25,commit_effect=commit)


    def pay_event(self,tenant,contract,sequence,kind,amount,*,acceptance=None,reference=None,payee="1devteam-fixture"):
        rid="financial:"+fingerprint([tenant,contract,sequence])
        value={"version":2,"tenant":tenant,"contract":contract,"provider_id":rid,"amount_cents":amount,
               "status":"SETTLED","book":"paper:USD","kind":kind,"sequence":sequence,"payee":payee,
               "acceptance":acceptance,"reference":reference}
        with closing(self.connect()) as c:
            c.execute("INSERT INTO payments VALUES(?,?,?)",(tenant,rid,canonical(value)));c.commit()
        return rid

    def payments_for_contract(self,tenant,contract):
        with closing(self.connect()) as c:
            rows=[json.loads(x[0]) for x in c.execute("SELECT body FROM payments WHERE tenant=?",(tenant,))]
        return sorted((x for x in rows if x["contract"]==contract),key=lambda x:x.get("sequence",1))


    def close_financial(self,tenant,contract,acceptance):
        """Independent fixture closing statement bound to the complete visible payment inventory."""
        inventory=self.payments_for_contract(tenant,contract)
        if not inventory or any(v.get("version")!=2 for v in inventory):raise ValueError("version 2 inventory required")
        a=self.acceptance(tenant,contract)
        if not a or fingerprint(a)!=acceptance:raise ValueError("acceptance mismatch")
        raw={"tenant":tenant,"contract":contract,"acceptance":acceptance,"status":"CLOSED","inventory_digest":fingerprint(inventory)}
        v={**raw,"closure_id":fingerprint(raw)}
        with closing(self.connect()) as c:
            c.execute("INSERT OR IGNORE INTO financial_closures VALUES(?,?,?,?)",(tenant,contract,v["closure_id"],canonical(v)));c.commit()
        return v

    def financial_closure(self,tenant,contract):
        with closing(self.connect()) as c:
            row=c.execute("SELECT body FROM financial_closures WHERE tenant=? AND contract=? ORDER BY rowid DESC LIMIT 1",(tenant,contract)).fetchone()
        return json.loads(row[0]) if row else None
