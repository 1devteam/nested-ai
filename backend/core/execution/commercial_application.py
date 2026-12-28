"""Bounded commercial ingress and projections over existing report/treasury owners."""

from fastapi import HTTPException
from backend.core.execution.identity import fingerprint, identity
from backend.economy.treasury.allocation import (
    Allocation,
    ReportOffer,
    InternalOpportunity,
    opportunity_terms,
)
from backend.economy.treasury.commercial import (
    CommercialSettlement,
    event_summary,
    book_events,
    verified_closure,
)
from backend.economy.treasury.paper import PaperTreasury


class CommercialApplication:
    def __init__(self, application):
        self.app = application
        self.repo = application.repo
        self.reader = application.provider

    def find(self, user, contract, *, required=True, state=None):
        t, p = self.app.scope(user)
        db = self.repo.tenant_snapshot(t) if state is None else state
        matches = [
            (k, v)
            for k, v in db["commands"].items()
            if v["principal"] == p
            and v["intent"].get("commercial", {}).get("contract") == contract
            and v["intent"].get("metadata", {}).get("commercial_offer")
        ]
        if len(matches) == 1:
            return db, *matches[0]
        if required:
            raise HTTPException(404, "Commercial contract not found")
        return None

    async def admit(
        self,
        user,
        wf,
        lead,
        goal,
        offer_id,
        *,
        prepare_only=False,
        qualification=None,
        semantic_scope=None,
        native_plan=None,
    ):
        t, p = self.app.scope(user)
        raw = self.reader.opportunity(t, offer_id)
        try:
            offer = ReportOffer(**raw)
        except (TypeError, ValueError):
            raise HTTPException(422, "Independent report offer required")
        if any(
            type(v) is not int or v <= 0
            for v in (offer.collectible_cents, offer.liability_cents, offer.expiry)
        ):
            raise HTTPException(
                422, "Offer prices and expiry require positive integer fixture values"
            )
        expected_cap = len(wf.roles) * 100
        if (
            offer.tenant != t
            or offer.identity != offer_id
            or offer.principal != p
            or offer.lead_id != lead.id
            or offer.workforce_id != wf.id
            or offer.goal_digest != fingerprint(goal)
            or offer.capability != "reviewer"
            or offer.category != "artifact:review"
            or offer.currency != "paper:USD"
            or offer.liability_cents != expected_cap
            or not isinstance(lead.research_data, dict)
        ):
            raise HTTPException(
                422, "Offer does not bind the requested customer, goal and workforce"
            )
        existing = self.find(user, offer_id, required=False)
        if existing:
            if prepare_only:
                raise HTTPException(409, "Offer already admitted")
            if existing[2]["intent"]["metadata"]["commercial_offer"] != raw:
                raise HTTPException(409, "Offer changed")
            return self.view(user, offer_id)
        proposal = await Allocation(self.repo, self.app.observer).propose(
            t,
            [offer],
            bind_qualification=qualification is not None
            or offer_id.startswith("offer:")
            or offer.required_proof is not None,
            semantic_scopes={offer_id: semantic_scope},
        )
        if proposal["selected"] != offer.identity:
            raise HTTPException(409, "Offer not learned, affordable, current and economic")
        q = qualification or next(
            (a.get("qualification") for a in proposal["alternatives"] if a["id"] == offer_id), None
        )
        prepared = await self.app.admit_workforce(
            user,
            "commercial:" + offer.identity,
            wf,
            goal,
            wf.pipeline_type,
            None,
            deliverable="verified_report",
            commercial=raw,
            prepare_only=prepare_only,
            qualification=q,
            native_plan=native_plan,
        )
        return prepared if prepare_only else self.view(user, offer_id)

    async def compare(
        self,
        user,
        offer_ids,
        *,
        state=None,
        include_internal=False,
        semantic_scopes=None,
        derived_sources=None,
    ):
        t, p = self.app.scope(user)
        available = []
        excluded = []
        if len(set(offer_ids)) != len(offer_ids):
            raise HTTPException(422, "Duplicate offer identity")
        for oid in offer_ids:
            derived = (derived_sources or {}).get(oid)
            if derived:
                from .economic_cycle import trial_terms

                raw = trial_terms(self.reader, t, p, derived["binding"])
                if raw != derived["terms"]:
                    raw = None
            else:
                raw = self.reader.opportunity(t, oid)
            try:
                o = (
                    InternalOpportunity(**raw)
                    if include_internal and isinstance(raw, dict) and "kind" in raw
                    else ReportOffer(**raw)
                )
            except (TypeError, ValueError):
                excluded.append({"id": oid, "eligible": False, "reason": "unavailable"})
                continue
            internal = isinstance(o, InternalOpportunity)
            common = (o.principal, o.tenant, o.identity, o.currency) == (
                p,
                t,
                oid,
                "paper:USD",
            ) and all(type(v) is int and v > 0 for v in (o.liability_cents, o.expiry))
            valid = (
                (
                    o.collectible_cents == 0
                    and (
                        o.capability == "researcher"
                        or (o.capability == "reviewer" and o.category == "artifact:review")
                    )
                    and o.kind in ("research", "learning", "improvement")
                )
                if internal
                else (
                    o.capability == "reviewer"
                    and o.category == "artifact:review"
                    and type(o.collectible_cents) is int
                    and o.collectible_cents > 0
                )
            )
            if not common or not valid:
                excluded.append({"id": oid, "eligible": False, "reason": "unavailable"})
                continue
            if internal:
                db = self.repo.tenant_snapshot(t) if state is None else state
                prior = any(
                    v["intent"].get("metadata", {}).get("internal_offer", {}).get("identity") == oid
                    for v in db["commands"].values()
                )
            else:
                prior = bool(self.find(user, oid, required=False, state=state))
            if prior:
                excluded.append({"id": oid, "eligible": False, "reason": "already_bound"})
                continue
            available.append(o)
        result = await Allocation(self.repo, self.app.observer).propose(
            t,
            available,
            state=state,
            bind_qualification=include_internal,
            semantic_scopes=semantic_scopes,
            derived_sources=derived_sources,
        )
        result["alternatives"].extend(excluded)
        return result

    def view(self, user, contract, *, state=None):
        db, key, row = self.find(user, contract, state=state)
        t, p = self.app.scope(user)
        terms = row["intent"]["metadata"]["commercial_offer"]
        acceptance = db["acceptances"].get(identity(t, contract))
        payments = [
            v
            for v in db["payment_receipts"].values()
            if v["tenant"] == t and v["contract"] == contract
        ]
        payment = payments[0] if len(payments) == 1 else None
        from .artifacts import reviewed_report

        proof = reviewed_report(db, key, self.reader, t, p)
        report = {"binding": proof[0], "report": proof[1]} if proof else None
        summary = event_summary(db, self.reader, t, contract)
        closure = (
            verified_closure(self.reader, t, contract, acceptance, payments)
            if summary and not summary["unearned_cents"]
            else None
        )
        if summary is not None:
            if acceptance and acceptance["status"] == "REJECTED":
                status = "declined_with_receipts"
            elif not acceptance:
                status = "advance_received"
            elif summary["earned_cents"] == terms["collectible_cents"]:
                status = "settled"
            elif closure:
                status = "closed_adjusted"
            elif summary["refund_cents"]:
                status = "adjusted"
            else:
                status = "partially_settled"
        elif payment:
            status = "settled"
        elif acceptance:
            status = (
                "customer_declined" if acceptance["status"] == "REJECTED" else "accepted_unpaid"
            )
        elif row["state"] == "succeeded" and report:
            status = "awaiting_customer"
        elif row["state"] in ("failed", "cancelled"):
            status = row["state"]
        else:
            status = "fulfillment_pending"
        result = {
            "contract": contract,
            "run_id": self.app.public(key),
            "status": status,
            "mode": "paper",
            "terms": terms,
            "report": report,
            "customer_acceptance": acceptance,
            "payment_receipt": payment,
            "recognized_revenue_cents": payment["amount_cents"] if payment else 0,
        }
        if summary is not None:
            result.update(
                financial_receipts=book_events(db, t, contract),
                financial_summary=summary,
                recognized_revenue_cents=summary["earned_cents"],
                payment_receipt=None,
            )
        if closure:
            result["financial_closure"] = closure
        return result

    async def reconcile(self, user, contract, payment_receipt_id=None):
        db, key, row = self.find(user, contract)
        t, p = self.app.scope(user)
        settlement = CommercialSettlement(self.repo)
        # Only a readback from independent customer/financial provider can change paper truth.
        candidate = self.reader.payment(t, payment_receipt_id) if payment_receipt_id else None
        early = (
            isinstance(candidate, dict)
            and candidate.get("version") == 2
            and candidate.get("acceptance") is None
        )
        if early:
            if not settlement.settle(t, p, contract, payment_receipt_id):
                raise HTTPException(409, "Matching independently read financial event unavailable")
            if self.reader.acceptance(t, contract):
                if not settlement.accept(t, p, key, contract):
                    raise HTTPException(409, "Customer decision held; incurred event retained")
        else:
            if not settlement.accept(t, p, key, contract):
                raise HTTPException(409, "Matching independent customer decision unavailable")
            if payment_receipt_id and not settlement.settle(t, p, contract, payment_receipt_id):
                raise HTTPException(409, "Matching independent settled payment unavailable")
        if not payment_receipt_id and hasattr(self.reader, "payments_for_contract"):
            for event in self.reader.payments_for_contract(t, contract):
                if event.get("version") == 2:
                    if not settlement.settle(t, p, contract, event["provider_id"]):
                        # Already incurred but not reconciled: never invent finality.
                        raise HTTPException(409, "Financial sequence held for reconciliation")

        try:
            await self.app.observer.observe_commercial(t, contract)
        except Exception as exc:
            self.app.trace.append(
                {"contract": contract, "payment_observation_pending": type(exc).__name__}
            )
        return self.view(user, contract)

    def dashboard(self, user, *, state=None):
        t, p = self.app.scope(user)
        db = self.repo.tenant_snapshot(t) if state is None else state
        contracts = [
            r["intent"]["commercial"]["contract"]
            for r in db["commands"].values()
            if r["principal"] == p and r["intent"].get("metadata", {}).get("commercial_offer")
        ]
        views = [self.view(user, c, state=db) for c in sorted(set(contracts))]
        # The shared tenant book is labeled as paper accounting; contract detail remains
        # principal-scoped.
        out = {
            "mode": "paper",
            "currency": "USD",
            "tenant_balance_cents": PaperTreasury.balance(db, t),
            "tenant_reserved_cents": PaperTreasury.reserved(db, t),
            "tenant_spendable_cents": PaperTreasury.spendable(db, t),
            "tenant_recognized_revenue_cents": -sum(
                j["postings"].get("revenue", 0) for j in db["journals"].values()
            ),
            "tenant_expense_cents": sum(
                j["postings"].get("expense", 0) for j in db["journals"].values()
            ),
            "contracts": [
                {k: v[k] for k in ("contract", "status", "recognized_revenue_cents", "run_id")}
                for v in views
            ],
        }
        if any(x.get("version") == 2 for x in db["payment_receipts"].values()):
            out["tenant_unearned_liability_cents"] = -sum(
                j["postings"].get("unearned", 0) for j in db["journals"].values()
            )
            out["tenant_net_contribution_cents"] = (
                out["tenant_recognized_revenue_cents"] - out["tenant_expense_cents"]
            )
            out["beneficiary"] = "1devteam-fixture"
            out["real_income_verified"] = False
        return out

    def enterprise_view(self, user):
        from .economic_cycle import EconomicCycle
        from .workforce import Workforce
        from collections import Counter

        t, p = self.app.scope(user)
        state = self.repo.tenant_snapshot(t)
        import json

        schedules = []
        for k, row in state["schedules"].items():
            if row["principal"] == p and not row["deleted"] and "economic_cycle" in row["intent"]:
                sid = json.loads(k)[1]
                history = EconomicCycle(self.app).history(user, sid, state=state)
                schedules.append(
                    {
                        "schedule": sid,
                        "policy": history["policy"],
                        "committed_liability_cents": history["committed_liability_cents"],
                        "occurrences": history["occurrences"],
                        "revision": history["revision"],
                        "strategy_history": history["strategy_history"],
                    }
                )
        roots = [
            r
            for r in state["commands"].values()
            if r["principal"] == p and not r["intent"].get("parent")
        ]
        resource = Workforce.capacity_view(self.repo, state, t, p)
        return {
            "purpose": "Generate income for 1DevTeam LLC",
            "mode": "paper",
            "real_income_verified": False,
            "paper": self.dashboard(user, state=state),
            "role_capacity": (
                {
                    "mode": "observed_fixture_workforce",
                    "limits": resource["caps"],
                    "available": resource["free"],
                }
                if resource is not None
                else None
            ),
            "principal_root_states": dict(Counter(r["state"] for r in roots)),
            "tenant_busy_workforce_count": len(Workforce.busy_workforces(state, t)),
            "economic_schedules": schedules,
            **(
                {
                    "research_source": self.app.source_mode(),
                    "source_data_mode": "actual_public_read_only",
                }
                if self.app.source_mode() != "fixture"
                else {}
            ),
            **(
                {"learning_storage": self.app.observer.learning_storage(t)}
                if getattr(self.app, "configured_paper", False)
                else {}
            ),
        }

    def create_quote(self, user, token, demand, price, agent, *, acquisition=None):
        t, p = self.app.scope(user)
        raw = self.reader.opportunity(t, demand)
        if not self.app.agent_lookup(t, agent):
            raise HTTPException(404, "Agent unavailable")
        payload = {
            "operation": OFFER_DRAFT,
            "demand": demand,
            "terms_digest": fingerprint(raw),
            "price_cents": price,
            "agent_id": agent,
        }
        draft = expected_quote(payload, self.reader, t, p)
        if not draft or raw["expiry"] <= self.repo.now:
            raise HTTPException(
                422, "Scoped current independent demand and feasible price required"
            )
        from backend.database.session import SessionLocal
        from backend.database.models import Lead, Workforce

        with SessionLocal() as db:
            lead = db.query(Lead).filter_by(id=raw["lead_id"], tenant_id=t, created_by=p).first()
            wf = (
                db.query(Workforce)
                .filter_by(id=raw["workforce_id"], tenant_id=t, is_active=True)
                .first()
            )
            if not lead or not wf or len(wf.roles) * 100 != raw["liability_cents"]:
                raise HTTPException(409, "Demand has no matching customer/workforce")
        cap = raw["liability_cents"]
        if price <= cap + 50:
            raise HTTPException(422, "Price must account for execution and acquisition allowance")
        intent = {
            "paid": False,
            "deadline": min(100000, raw["expiry"]),
            "metadata": {"entry": "commercial_quote", "agent_id": agent},
            "paper_quote": {"book": "paper:USD", "max_cost_cents": 25},
            "effects": {"work": payload},
        }
        if acquisition:
            intent["metadata"]["strategy_acquisition"] = acquisition
        binding = identity("commercial-quote", token)
        key = self.app.admit.submit(
            t, p, binding, intent, self.app.grant(t, p, intent, binding=binding)
        )
        if key is None:
            raise HTTPException(409, "Quote held")
        return self.quote_view(user, self.app.public(key))

    def quote_view(self, user, pub):
        from .artifacts import proof_binding

        t, p = self.app.scope(user)
        k, row = self.app.get(user, pub)
        if row["intent"].get("metadata", {}).get("entry") != "commercial_quote":
            raise HTTPException(404, "Quote not found")
        state = self.repo.tenant_snapshot(t)
        draft = proof_binding(state, k, self.reader, t, p)
        sk = state["keys"].get(identity(t, p, identity("commercial-submit", k)))
        submission = proof_binding(state, sk, self.reader, t, p) if sk else None
        return {
            "quote_id": pub,
            "state": row["state"],
            "draft": draft[1] if draft else None,
            "draft_digest": draft[0]["artifact_digest"] if draft else None,
            "submission_id": self.app.public(sk) if sk else None,
            "response": submission[1] if submission else None,
            "mode": "fixture",
        }

    def submit_quote(self, user, pub, digest, fixture_only):
        t, p = self.app.scope(user)
        if fixture_only is not True:
            raise HTTPException(422, "Only explicitly isolated fixture communication is available")
        k, row = self.app.get(user, pub)
        view = self.quote_view(user, pub)
        if not view["draft"] or view["draft_digest"] != digest:
            raise HTTPException(409, "Bound verified quote digest required")
        source = row["intent"]["effects"]["work"]
        payload = {
            "operation": OFFER_SUBMIT,
            "quote": k,
            "quote_digest": digest,
            "agent_id": source["agent_id"],
        }
        intent = {
            "paid": False,
            "deadline": row["intent"]["deadline"],
            "metadata": {"entry": "commercial_submission", "agent_id": source["agent_id"]},
            "paper_quote": {"book": "paper:USD", "max_cost_cents": 25},
            "effects": {"work": payload},
        }
        if row["intent"].get("metadata", {}).get("strategy_acquisition"):
            intent["metadata"]["strategy_acquisition"] = row["intent"]["metadata"][
                "strategy_acquisition"
            ]
        binding = identity("commercial-submit", k)
        key = self.app.admit.submit(
            t, p, binding, intent, self.app.grant(t, p, intent, binding=binding)
        )
        if key is None:
            raise HTTPException(409, "Offer submission held")
        return self.quote_view(user, pub)


OFFER_DRAFT = "fixture_offer_draft"
OFFER_SUBMIT = "fixture_offer_submit"


def expected_quote(payload, reader, t, p):
    raw = reader.opportunity(t, payload.get("demand"))
    if (
        not isinstance(raw, dict)
        or set(raw)
        != {
            "identity",
            "tenant",
            "principal",
            "kind",
            "lead_id",
            "workforce_id",
            "goal",
            "max_price_cents",
            "liability_cents",
            "expiry",
        }
        or raw["kind"] != "demand"
        or (raw["tenant"], raw["principal"], raw["identity"]) != (t, p, payload.get("demand"))
        or not all(isinstance(raw[k], str) and raw[k] for k in ("goal", "lead_id", "workforce_id"))
        or any(
            type(raw[k]) is not int or raw[k] <= 0
            for k in ("max_price_cents", "liability_cents", "expiry")
        )
        or fingerprint(raw) != payload.get("terms_digest")
    ):
        return None
    price = payload.get("price_cents")
    if type(price) is not int or not raw["liability_cents"] + 50 < price <= raw["max_price_cents"]:
        return None
    return {
        "ok": True,
        "kind": "quote",
        "demand": raw["identity"],
        "lead_id": raw["lead_id"],
        "workforce_id": raw["workforce_id"],
        "goal": raw["goal"],
        "price_cents": price,
        "max_liability_cents": raw["liability_cents"],
        "terms_digest": fingerprint(raw),
        "expiry": raw["expiry"],
        "fixture_only": True,
    }


def quote_for_submission(db, payload, reader, t, p, *, depth=0):
    from .artifacts import proof_binding

    link = proof_binding(db, payload.get("quote"), reader, t, p, depth=depth)
    if (
        not link
        or link[0]["artifact_digest"] != payload.get("quote_digest")
        or link[1].get("kind") != "quote"
    ):
        return None
    row = db["commands"][payload["quote"]]
    source = row["intent"]["effects"]["work"]
    return link[1] if expected_quote(source, reader, t, p) == link[1] else None


def verify_offer_response(db, payload, artifact, reader, t, p, depth=0):
    draft = quote_for_submission(db, payload, reader, t, p, depth=depth)
    if not draft or set(artifact) != {
        "ok",
        "kind",
        "demand",
        "quote_digest",
        "status",
        "offer",
        "fixture_only",
    }:
        return False
    if (
        artifact["ok"] is not True
        or artifact["kind"] != "offer_response"
        or artifact["fixture_only"] is not True
        or artifact["demand"] != draft["demand"]
        or artifact["quote_digest"] != payload["quote_digest"]
    ):
        return False
    if artifact["status"] == "DECLINED":
        return artifact["offer"] is None
    if artifact["status"] != "AGREED" or not isinstance(artifact["offer"], str):
        return False
    raw = reader.opportunity(t, artifact["offer"])
    return raw == opportunity_terms(
        ReportOffer(
            artifact["offer"],
            t,
            "artifact:review",
            "reviewer",
            draft["price_cents"],
            draft["max_liability_cents"],
            draft["expiry"],
            p,
            draft["lead_id"],
            draft["workforce_id"],
            fingerprint(draft["goal"]),
            "paper:USD",
        )
    )
