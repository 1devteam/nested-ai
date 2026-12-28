"""Nominal, explicit fixture economic cycles through existing Scheduling/Admission.
The immutable occurrence is the decision record; there is no second queue or ledger.
"""

import json
import asyncio
from fastapi import HTTPException
from .identity import fingerprint, identity
from .commercial_application import CommercialApplication
from backend.economy.treasury.allocation import ReportOffer, Allocation, InternalOpportunity
from backend.economy.treasury.paper import PaperTreasury
from backend.economy.treasury.experience import commercial_evidence
from backend.observation.verified_outcome import commercial_frame


def validate_policy(request, payload):
    policy = payload.get("economic_cycle")
    base = {
        "fixture_only",
        "market",
        "goals",
        "max_offer_liability_cents",
        "max_total_liability_cents",
    }
    extra = {
        "portfolio_version",
        "max_members_per_slot",
        "max_outstanding_contracts",
        "max_outstanding_liability_cents",
    }
    enterprise = {"internal_goals", "max_internal_liability_cents"}
    strategic = {"strategy"}
    if (
        set(payload) != {"economic_cycle"}
        or not isinstance(policy, dict)
        or set(policy)
        not in (
            base,
            base | extra,
            base | extra | enterprise,
            base | extra | enterprise | strategic,
        )
        or policy["fixture_only"] is not True
        or not isinstance(policy["market"], str)
        or not 0 < len(policy["market"]) <= 128
        or not isinstance(policy["goals"], list)
        or not 1 <= len(policy["goals"]) <= 8
        or any(not isinstance(g, str) or not 0 < len(g) <= 1000 for g in policy["goals"])
        or len(set(policy["goals"])) != len(policy["goals"])
        or any(
            type(policy[k]) is not int
            for k in ("max_offer_liability_cents", "max_total_liability_cents")
        )
        or not 0
        < policy["max_offer_liability_cents"]
        <= policy["max_total_liability_cents"]
        <= 50000
        or not request.nominal_start
        or not 1 <= request.max_runs <= 100
        or request.cron_expression is not None
    ):
        raise HTTPException(
            422,
            "Explicit bounded fixture market, goals, total/per-offer cap and nominal "
            "interval required",
        )
    if "portfolio_version" in policy and (
        type(policy["portfolio_version"]) is not int
        or policy["portfolio_version"] not in (2, 3)
        or any(type(policy[k]) is not int for k in extra - {"portfolio_version"})
        or not 1 <= policy["max_members_per_slot"] <= 8
        or not policy["max_members_per_slot"] <= policy["max_outstanding_contracts"] <= 64
        or not policy["max_offer_liability_cents"]
        <= policy["max_outstanding_liability_cents"]
        <= 50000
    ):
        raise HTTPException(422, "Portfolio needs explicit bounded width and outstanding exposure")
    if policy.get("portfolio_version") == 3:
        if (
            set(policy) not in (base | extra | enterprise, base | extra | enterprise | strategic)
            or not isinstance(policy["internal_goals"], list)
            or not policy["internal_goals"]
            or any(
                not isinstance(g, str) or g not in policy["goals"] for g in policy["internal_goals"]
            )
            or len(set(policy["internal_goals"])) != len(policy["internal_goals"])
            or type(policy["max_internal_liability_cents"]) is not int
            or not 0 < policy["max_internal_liability_cents"] <= policy["max_total_liability_cents"]
        ):
            raise HTTPException(
                422, "Enterprise cycle needs explicitly bounded internal investment and goals"
            )
    elif (enterprise | strategic) & set(policy):
        raise HTTPException(422, "Internal work requires enterprise delegation")
    if "strategy" in policy and not valid_strategy(policy["strategy"]):
        raise HTTPException(
            422, "Explicit versioned strategic objective and service scope required"
        )


def valid_strategy(value):
    if (
        not isinstance(value, dict)
        or set(value)
        not in (
            {"objective", "revision", "services", "min_net_cents"},
            {
                "objective",
                "revision",
                "services",
                "min_net_cents",
                "acquisition_cap_cents",
                "max_quotes_per_slot",
            },
            {
                "objective",
                "revision",
                "services",
                "min_net_cents",
                "acquisition_cap_cents",
                "max_quotes_per_slot",
                "auto_trial_priority",
            },
        )
        or value["objective"] != "income_for_1devteam"
        or type(value["revision"]) is not int
        or not 1 <= value["revision"] <= 10000
        or type(value["min_net_cents"]) is not int
        or not 1 <= value["min_net_cents"] <= 50000
        or not isinstance(value["services"], list)
        or not 1 <= len(value["services"]) <= 8
    ):
        return False
    if "acquisition_cap_cents" in value and (
        type(value["acquisition_cap_cents"]) is not int
        or not 50 <= value["acquisition_cap_cents"] <= 50000
        or type(value["max_quotes_per_slot"]) is not int
        or not 1 <= value["max_quotes_per_slot"] <= 8
    ):
        return False
    if "auto_trial_priority" in value and (
        type(value["auto_trial_priority"]) is not int
        or not 1 <= value["auto_trial_priority"] <= 100
    ):
        return False
    service = value["services"]
    if any(
        not isinstance(x, dict)
        or set(x) != {"category", "cities", "max_quantity"}
        or not isinstance(x["category"], str)
        or not 1 <= len(x["category"]) <= 100
        or not isinstance(x["cities"], list)
        or not 1 <= len(x["cities"]) <= 16
        or any(not isinstance(c, str) or not 1 <= len(c) <= 100 for c in x["cities"])
        or len(set(x["cities"])) != len(x["cities"])
        or type(x["max_quantity"]) is not int
        or not 1 <= x["max_quantity"] <= 100
        for x in service
    ):
        return False
    return len(set(x["category"] for x in service)) == len(service)


def fits_strategy(strategy, criteria):
    if not criteria:
        return False
    return all(
        any(
            category == service["category"]
            and city in service["cities"]
            and type(quantity) is int
            and 0 < quantity <= service["max_quantity"]
            for service in strategy["services"]
        )
        for category, city, quantity in criteria
    )


async def strategic_criteria(tenant, operation, goal, strategy):
    from backend.ile_engine.language import prepare_work_language

    language = await prepare_work_language(
        goal, consumer="economic_strategy", tenant_id=tenant, operation_id=operation
    )
    criteria = sorted([list(x[:3]) for x in language.research_objectives]) if language else []
    return criteria if fits_strategy(strategy, criteria) else None


async def strategic_goal(tenant, operation, goal, strategy):
    return bool(await strategic_criteria(tenant, operation, goal, strategy))


def strategic_tasks(strategy, tasks):
    criteria = [x["criteria"] for x in tasks if x.get("role") == "researcher" and "criteria" in x]
    return fits_strategy(strategy, [(x["category"], x["city"], x["quantity"]) for x in criteria])


def occurrences(db, tenant, schedule):
    return sorted(
        [
            (oid, r)
            for oid, r in db["occurrences"].items()
            if json.loads(oid)[:2] == [tenant, schedule] and "economic" in r
        ],
        key=lambda x: x[1]["sequence"],
    )


def bounded_market(reader, tenant, principal, policy, slot):
    raw = reader.market_slot(tenant, policy["market"], slot)
    if (
        not isinstance(raw, dict)
        or set(raw) != {"tenant", "principal", "market", "slot", "offers"}
        or (raw["tenant"], raw["principal"], raw["market"], raw["slot"])
        != (tenant, principal, policy["market"], slot)
        or not isinstance(raw["offers"], list)
        or len(raw["offers"]) > 64
        or any(
            not isinstance(x, dict)
            or set(x) != {"id", "goal"}
            or not isinstance(x["id"], str)
            or not 0 < len(x["id"]) <= 128
            or not isinstance(x["goal"], str)
            or not 0 < len(x["goal"]) <= 1000
            for x in raw["offers"]
        )
        or len({x["id"] for x in raw["offers"]}) != len(raw["offers"])
    ):
        return None
    return raw


def acquisition_current(state, reader, t, p, intent, repo=None):
    from .lifecycle import Scheduling

    meta = intent.get("metadata", {}).get("strategy_acquisition")
    if not meta:
        return True
    if not isinstance(meta, dict) or set(meta) != {
        "schedule",
        "slot",
        "strategy",
        "market_digest",
        "demand",
        "terms_digest",
    }:
        return False
    row = state["schedules"].get(identity(t, meta["schedule"]))
    if not row or row["principal"] != p or Scheduling.next_nominal(row) != meta["slot"]:
        return False
    policy = row["intent"].get("economic_cycle", {})
    strategy = policy.get("strategy")
    if not strategy or strategy != meta["strategy"] or "acquisition_cap_cents" not in strategy:
        return False
    source = bounded_market(reader, t, p, policy, meta["slot"])
    if not source or fingerprint(source) != meta["market_digest"]:
        return False
    raw = reader.opportunity(t, meta["demand"])
    if (
        not raw
        or raw.get("kind") != "demand"
        or fingerprint(raw) != meta["terms_digest"]
        or raw.get("principal") != p
        or raw.get("tenant") != t
    ):
        return False
    if not any(
        x["id"] == meta["demand"] and x["goal"] == raw.get("goal") for x in source["offers"]
    ):
        return False
    if repo is not None:
        from .workforce import Workforce

        capacity = Workforce.capacity_view(repo, state, t, p, [raw.get("workforce_id")])
        if capacity is not None and not Workforce.fits_roles(
            capacity["roles"].get(raw.get("workforce_id")), capacity["free"]
        ):
            return False
    payload = intent.get("effects", {}).get("work", {})
    if payload.get("operation") == "fixture_offer_draft":
        return (
            payload.get("demand") == meta["demand"]
            and payload.get("terms_digest") == meta["terms_digest"]
        )
    if payload.get("operation") == "fixture_offer_submit":
        draft = state["commands"].get(payload.get("quote"))
        return bool(
            draft
            and draft["principal"] == p
            and draft["tenant"] == t
            and draft["intent"].get("metadata", {}).get("strategy_acquisition") == meta
        )
    return False


def acquisition_budget(state, t, p, intent):
    meta = intent.get("metadata", {}).get("strategy_acquisition")
    if not meta:
        return True
    existing = [
        r["intent"]
        for r in state["commands"].values()
        if r["tenant"] == t
        and r["principal"] == p
        and r["intent"].get("metadata", {}).get("strategy_acquisition", {}).get("schedule")
        == meta["schedule"]
    ]
    cap = sum(x["paper_quote"]["max_cost_cents"] for x in existing)
    if cap + intent["paper_quote"]["max_cost_cents"] > meta["strategy"]["acquisition_cap_cents"]:
        return False
    n = sum(
        x["metadata"]["strategy_acquisition"]["slot"] == meta["slot"]
        and x["effects"]["work"].get("operation") == "fixture_offer_draft"
        for x in existing
    )
    return (
        intent["effects"]["work"].get("operation") != "fixture_offer_draft"
        or n < meta["strategy"]["max_quotes_per_slot"]
    )


def acquisition_key(state, t, p, sid, demand):
    return state["keys"].get(
        identity(t, p, identity("commercial-quote", identity("strategy-quote", sid, demand)))
    )


def trial_terms(reader, t, p, binding):
    """Derive an internal capability investment from an independently read demand.
    It is NOT an external offer, and never written into the provider inventory.
    """
    from .commercial_application import expected_quote, OFFER_DRAFT

    if (
        not isinstance(binding, dict)
        or set(binding)
        != {
            "schedule",
            "slot",
            "demand",
            "terms_digest",
            "strategy_digest",
            "market_digest",
            "priority",
        }
        or type(binding["priority"]) is not int
        or binding["priority"] <= 0
    ):
        return None
    raw = reader.opportunity(t, binding["demand"])
    if not isinstance(raw, dict) or fingerprint(raw) != binding["terms_digest"]:
        return None
    quote = expected_quote(
        {
            "operation": OFFER_DRAFT,
            "demand": binding["demand"],
            "terms_digest": binding["terms_digest"],
            "price_cents": raw.get("max_price_cents"),
        },
        reader,
        t,
        p,
    )
    if not quote:
        return None
    from dataclasses import asdict

    ref = "trial:" + fingerprint(
        [t, p, binding["schedule"], binding["demand"], binding["terms_digest"]]
    )
    return asdict(
        InternalOpportunity(
            ref,
            t,
            "artifact:review",
            "reviewer",
            0,
            raw["liability_cents"],
            raw["expiry"],
            p,
            raw["workforce_id"],
            fingerprint(raw["goal"]),
            "learning",
            binding["priority"],
            "paper:USD",
        )
    )


def derived_trial_current(state, reader, t, p, binding, terms):
    from .lifecycle import Scheduling

    row = state["schedules"].get(identity(t, binding["schedule"]))
    if not row or row["principal"] != p or Scheduling.next_nominal(row) != binding["slot"]:
        return False
    policy = row["intent"].get("economic_cycle", {})
    strategy = policy.get("strategy", {})
    if (
        strategy.get("auto_trial_priority") != binding["priority"]
        or fingerprint(strategy) != binding["strategy_digest"]
    ):
        return False
    source = bounded_market(reader, t, p, policy, binding["slot"])
    raw = reader.opportunity(t, binding["demand"])
    return bool(
        source
        and fingerprint(source) == binding["market_digest"]
        and raw
        and any(
            x["id"] == binding["demand"] and x["goal"] == raw.get("goal") for x in source["offers"]
        )
        and trial_terms(reader, t, p, binding) == terms
        and terms["liability_cents"] <= policy["max_internal_liability_cents"]
    )


def project_demand_market(state, reader, t, p, sid, source, strategy, derived=None):
    from .artifacts import proof_binding

    if not strategy or "acquisition_cap_cents" not in strategy:
        return source, []
    result = []
    facts = []
    for item in source["offers"]:
        raw = reader.opportunity(t, item["id"])
        if not isinstance(raw, dict) or raw.get("kind") != "demand":
            result.append(item)
            continue
        k = acquisition_key(state, t, p, sid, item["id"])
        if not k:
            facts.append({"demand": item["id"], "status": "not_quoted"})
            continue
        draft = proof_binding(state, k, reader, t, p)
        sk = state["keys"].get(identity(t, p, identity("commercial-submit", k)))
        response = proof_binding(state, sk, reader, t, p) if sk else None
        prior_strategy = (
            state["commands"][k]["intent"]
            .get("metadata", {})
            .get("strategy_acquisition", {})
            .get("strategy")
        )
        fact = {
            "demand": item["id"],
            "status": (
                response[1]["status"]
                if response
                else "superseded" if prior_strategy != strategy else "pending"
            ),
            "draft": draft[0] if draft else None,
            "response": response[0] if response else None,
        }
        facts.append(fact)
        if (
            response
            and response[1]["status"] == "AGREED"
            and draft
            and draft[1]["goal"] == item["goal"]
        ):
            result.append({"id": response[1]["offer"], "goal": item["goal"]})
    for ref, item in sorted((derived or {}).items()):
        if not derived_trial_current(state, reader, t, p, item["binding"], item["terms"]):
            return None, []
        raw = reader.opportunity(t, item["binding"]["demand"])
        result.append({"id": ref, "goal": raw["goal"]})
    return {**source, "offers": result}, facts


def outcome_binding(tenant, evidence):
    return {
        "contract": evidence["terms"]["identity"],
        "status": evidence["status"],
        "decision_digest": evidence["decision"]["digest"],
        "payment_digest": fingerprint(evidence["payment"]) if evidence["payment"] else None,
        "observations": [x.identity for x in commercial_frame(tenant, evidence)],
    }


def portfolio(policy):
    return policy.get("portfolio_version") in (2, 3)


def members(row):
    d = row["economic"]
    if d.get("portfolio_version") in (2, 3):
        return d["members"]
    return (
        [
            {
                "contract": d["selected"],
                "command": row["command"],
                "liability_cents": d["liability_cents"],
            }
        ]
        if row.get("command")
        else []
    )


def basis(
    db,
    reader,
    tenant,
    principal,
    policy,
    terms,
    used,
    internal_used=0,
    semantic_scopes=None,
    repo=None,
):
    """Decision-relevant dependencies, not unrelated command/event/schedule bytes.
    A tenant transaction still owns all authority, cash, reservations and writes.
    Whole provider/ILE distributed atomicity is neither needed nor claimed.
    """
    cohorts = {
        (o.get("goal_digest"), o.get("liability_cents"))
        for o in terms.values()
        if isinstance(o, dict)
        and (o.get("tenant"), o.get("principal")) == (tenant, principal)
        and isinstance(o.get("goal_digest"), str)
        and type(o.get("liability_cents")) is int
    }
    from .workforce import Workforce
    from backend.economy.treasury.experience import service_signature

    semantic_cohorts = {
        (tuple(tuple(x) for x in value), terms[key]["liability_cents"])
        for key, value in (semantic_scopes or {}).items()
        if value and terms.get(key)
    }
    bound = []
    busy = Workforce.busy_workforces(db, tenant)
    outstanding = []
    facts = []
    mixed = policy.get("portfolio_version") == 3
    for key, row in db["commands"].items():
        term = row["intent"].get("metadata", {}).get("commercial_offer")
        internal = row["intent"].get("metadata", {}).get("internal_offer")
        if mixed and row["tenant"] == tenant and internal:
            bound.append(internal["identity"])
            if row["state"] not in ("succeeded", "failed", "cancelled") or db["reservations"].get(
                key, {}
            ).get("open"):
                outstanding.append(internal["liability_cents"])
        if row["tenant"] != tenant or not term:
            continue
        oid = term["identity"]
        bound.append(oid)
        active = row["state"] not in ("succeeded", "failed", "cancelled")
        if active:
            busy.add(term["workforce_id"])
        evidence = commercial_evidence(db, reader, tenant, oid)
        if not evidence and (
            row["state"] not in ("failed", "cancelled")
            or db["reservations"].get(key, {}).get("open")
        ):
            outstanding.append(term["liability_cents"])
        if row["principal"] == principal and (
            (term["goal_digest"], term["liability_cents"]) in cohorts
            or (service_signature(db, key), term["liability_cents"]) in semantic_cohorts
        ):
            facts.append(
                {
                    "contract": oid,
                    "state": row["state"],
                    "external": reader.acceptance(tenant, oid),
                    "canonical": db["acceptances"].get(identity(tenant, oid)),
                    "payments": sorted(
                        (
                            v
                            for v in db["payment_receipts"].values()
                            if (v["tenant"], v["contract"]) == (tenant, oid)
                        ),
                        key=lambda x: x["provider_id"],
                    ),
                    "verified": evidence,
                }
            )
    risk = {
        "contracts": len(outstanding),
        "liability_cents": sum(outstanding),
        "busy_workforce_digests": sorted(fingerprint(x) for x in busy),
    }
    cash = PaperTreasury.spendable(db, tenant)
    cap = max(
        0,
        min(
            cash,
            policy["max_total_liability_cents"] - used,
            policy["max_outstanding_liability_cents"] - risk["liability_cents"],
        ),
    )
    count = max(
        0,
        min(
            policy["max_members_per_slot"], policy["max_outstanding_contracts"] - risk["contracts"]
        ),
    )
    data = {
        "spendable": cash,
        "balance": PaperTreasury.balance(db, tenant),
        "reserved": PaperTreasury.reserved(db, tenant),
        "used": used,
        "risk": risk,
        "bound_contracts": sorted(bound),
        "cohorts": sorted(facts, key=lambda x: x["contract"]),
    }
    ids = [
        o["workforce_id"]
        for o in terms.values()
        if isinstance(o, dict) and isinstance(o.get("workforce_id"), str)
    ]
    resource = (
        Workforce.capacity_view(repo, db, tenant, principal, ids) if repo is not None else None
    )
    if resource is not None:
        # Only candidate-demanded roles can invalidate this economic choice.
        relevant = {r for v in resource["roles"].values() for r in v}
        resource = {
            "free": {r: v for r, v in resource["free"].items() if r in relevant},
            "roles": resource["roles"],
        }
        data["resources"] = resource
    if mixed:
        data["internal_used"] = internal_used
        result = (
            fingerprint(data),
            risk,
            cap,
            count,
            busy,
            max(0, min(cap, policy["max_internal_liability_cents"] - internal_used)),
        )
    else:
        result = (fingerprint(data), risk, cap, count, busy)
    return (*result, resource) if resource is not None else result


def resource_bound(limits):
    return limits[-1] if isinstance(limits[-1], dict) else None


def internal_bound(limits):
    return limits[5] if len(limits) > 5 and type(limits[5]) is int else None


def choice_members(proposal, terms, limits):
    if limits is None:
        single = Allocation.select_portfolio(proposal["alternatives"])
        if proposal["selected"] != single:
            return None
        return [] if single == "no_action" else [single]
    _, _, cap, count, busy = limits[:5]
    return Allocation.select_portfolio(
        proposal["alternatives"],
        terms,
        capacity=cap,
        max_members=count,
        busy_workforces=busy,
        internal_capacity=internal_bound(limits),
        resources=resource_bound(limits),
    )["selected"]


def stage_choice(owner, db, tenant, principal, schedule, kind, slot, job, choice):
    """One admission loop for both widths, under the existing occurrence transaction."""
    policy = job["intent"]["economic_cycle"]
    strategy = policy.get("strategy")
    wide = portfolio(policy)
    mixed = policy.get("portfolio_version") == 3
    reader = owner.repo.proof_reader
    if kind != "scheduled":
        return None
    raw_source = bounded_market(reader, tenant, principal, policy, owner.utc_slot(slot))
    if not raw_source:
        return None
    derived = choice.get("derived_trials", {})
    source, acquisitions = project_demand_market(
        db, reader, tenant, principal, schedule, raw_source, strategy, derived
    )
    if (
        source is None
        or source != choice["source"]
        or (
            strategy
            and "acquisition_cap_cents" in strategy
            and (
                raw_source != choice.get("source_input")
                or acquisitions != choice.get("acquisitions")
            )
        )
    ):
        return None
    history = occurrences(db, tenant, schedule)
    used = sum(r["economic"]["liability_cents"] for _, r in history)
    if choice["used_liability_cents"] != used:
        return None
    terms = {
        e["id"]: (
            derived[e["id"]]["terms"] if e["id"] in derived else reader.opportunity(tenant, e["id"])
        )
        for e in source["offers"]
    }
    if wide and terms != choice["terms"]:
        return None
    internal_used = sum(r["economic"].get("internal_liability_cents", 0) for _, r in history)
    limits = (
        basis(
            db,
            reader,
            tenant,
            principal,
            policy,
            terms,
            used,
            internal_used,
            choice.get("semantic_scopes"),
            repo=owner.repo,
        )
        if wide
        else None
    )
    if choice["state_digest"] != (limits[0] if wide else fingerprint(db)):
        return None
    if not wide:
        previous = next((r for _, r in reversed(history) if r["command"]), None)
        evidence = (
            commercial_evidence(db, reader, tenant, previous["economic"]["selected"])
            if previous
            else None
        )
        if previous and not evidence:
            return None
        if choice["previous_outcome"] != (outcome_binding(tenant, evidence) if evidence else None):
            return None
    proposal = choice["proposal"]
    selected = choice_members(proposal, terms, limits)
    if (
        selected is None
        or selected != choice["selected"]
        or set(selected) != set(choice["prepared"])
    ):
        return None
    result = []
    amount = 0
    internal_amount = 0
    from .workforce import Workforce

    for ref in selected:
        term = terms.get(ref)
        market = next((e for e in source["offers"] if e["id"] == ref), None)
        token, intent, grant, tasks, cost = choice["prepared"][ref]
        inside = bool(
            mixed and term and term.get("kind") in ("research", "learning", "improvement")
        )
        expected_meta = "internal_offer" if inside else "commercial_offer"
        token_prefix = "internal:" if inside else "commercial:"
        if (
            not term
            or not market
            or (not strategy and market["goal"] not in policy["goals"])
            or token != identity("workforce", token_prefix + ref)
            or (job["intent"].get("execution") == "ile_economic_cycle")
            != (intent.get("execution") == "ile_verified_plan")
            or term != intent.get("metadata", {}).get(expected_meta)
            or term["identity"] != ref
            or (term["tenant"], term["principal"]) != (tenant, principal)
            or term["goal_digest"] != fingerprint(market["goal"])
            or term["liability_cents"] != cost
            or term["expiry"] <= owner.repo.now
            or not 0 < cost <= policy["max_offer_liability_cents"]
            or used + amount + cost > policy["max_total_liability_cents"]
            or (wide and amount + cost > limits[2])
            or (
                inside
                and (
                    (not strategy and market["goal"] not in policy["internal_goals"])
                    or internal_amount + cost > limits[5]
                )
            )
            or (
                strategy
                and (
                    not strategic_tasks(strategy, tasks)
                    or sorted(
                        [
                            list(x["criteria"][k] for k in ("category", "city", "quantity"))
                            for x in tasks
                            if "criteria" in x
                        ]
                    )
                    != choice.get("semantic_scopes", {}).get(ref)
                    or (
                        not inside
                        and not any(
                            a["id"] == ref and a["net"] >= strategy["min_net_cents"]
                            for a in proposal["alternatives"]
                        )
                    )
                )
            )
            or any(
                r["intent"].get("metadata", {}).get(k, {}).get("identity") == ref
                for r in db["commands"].values()
                for k in ("commercial_offer", "internal_offer")
            )
        ):
            return None
        key = Workforce(owner.repo).stage_plan(
            db, tenant, principal, token, intent, grant, tasks, cost
        )
        if key is None:
            return None
        amount += cost
        if inside:
            internal_amount += cost
            result.append(
                {"work": ref, "kind": "internal", "command": key, "liability_cents": cost}
            )
        else:
            member = {"contract": ref, "command": key, "liability_cents": cost}
            if mixed:
                member.update(work=ref, kind="commercial")
            result.append(member)
    d = {
        "market": source,
        "market_digest": fingerprint(source),
        "proposal": proposal,
        "selected": selected if wide else selected[0] if selected else "no_action",
        "liability_cents": amount,
        "source_state_digest": choice["state_digest"],
        "cumulative_liability_cents": used + amount,
    }
    if not wide:
        d["previous_outcome"] = choice["previous_outcome"]
        return (result[0]["command"] if result else None), d
    # No second queue, parent record or foreign raw terms. Commit only the
    # selected binding, aggregate risk and hash of full independent source.
    selection = Allocation.select_portfolio(
        proposal["alternatives"],
        terms,
        capacity=limits[2],
        max_members=limits[3],
        busy_workforces=limits[4],
        internal_capacity=internal_bound(limits),
        resources=resource_bound(limits),
    )
    if selection["selected"] != selected or selection["liability_cents"] != amount:
        return None
    selection.pop("busy_workforces")
    resources = resource_bound(limits)
    if resources is not None:
        # Same optimizer, same factual opportunity/cash/qualification basis;
        # vary only role supply. The result is a proposal, never a reservation,
        # a promise of earnings, an authorization or a resource purchase.
        comparison = Allocation.select_portfolio(
            proposal["alternatives"],
            terms,
            capacity=limits[2],
            max_members=limits[3],
            busy_workforces=limits[4],
            internal_capacity=internal_bound(limits),
            resources={**resources, "free": {r: 64 for r in resources["free"]}},
        )
        missing = {
            r: v - resources["free"].get(r, 0)
            for r, v in comparison["role_reservations"].items()
            if v > resources["free"].get(r, 0)
        }
        paid_delta = comparison.get("paid_net_cents", comparison["net_cents"]) - selection.get(
            "paid_net_cents", selection["net_cents"]
        )
        internal_delta = comparison.get("internal_priority", 0) - selection.get(
            "internal_priority", 0
        )
        if missing and (paid_delta > 0 or (paid_delta == 0 and internal_delta > 0)):
            d["resource_gap"] = {
                "comparison_only": True,
                "role_units": missing,
                "conditional_paper_net_delta_cents": paid_delta,
                "noncash_priority_delta": internal_delta,
                "counterfactual_selected": comparison["selected"],
                "basis_digest": limits[0],
            }
    d.update(
        portfolio_version=policy["portfolio_version"],
        basis_kind="economic-dependencies-v1",
        terms_digest=fingerprint(terms),
        selection=selection,
        members=result,
        exposure_before=limits[1],
    )
    if mixed:
        d.update(
            internal_liability_cents=internal_amount,
            cumulative_internal_liability_cents=internal_used + internal_amount,
        )
    if strategy:
        d["strategy_objective"] = {
            "revision": strategy["revision"],
            "digest": fingerprint(strategy),
            "objective": strategy["objective"],
        }
    if strategy and "acquisition_cap_cents" in strategy:
        d.update(market_signal=raw_source, acquisitions=acquisitions)
    if derived:
        d["derived_trials"] = derived
    return None, d


class EconomicCycle:
    def __init__(self, app):
        self.app = app
        self.repo = app.repo
        self.reader = app.provider
        self.commercial = CommercialApplication(app)

    async def _observed(self, t, contract, *, state=None):
        evidence = await self.app.observer._read(
            commercial_evidence,
            self.repo.tenant_snapshot(t) if state is None else state,
            self.reader,
            t,
            contract,
        )
        if evidence is None:
            return None
        from backend.ile_engine.memory_index import Scope

        frame = commercial_frame(t, evidence)
        current = await self.app.observer.runtime(t).read(
            Scope(identities=tuple(x.identity for x in frame))
        )
        known = {x.identity: x for x in current.ledger.active()}
        if not all(known.get(x.identity) == x for x in frame):
            return None
        return outcome_binding(t, evidence)

    async def reconcile_existing(self):
        """One scoped scan of each independently incurred member; exact historic evidence reads."""
        for t in self.app.tenants:
            state = self.repo.tenant_snapshot(t)
            seen = set()
            for r in state["occurrences"].values():
                if "economic" not in r:
                    continue
                p = r["principal"]
                if not self.app.principal_lookup(t, p):
                    continue
                for m in members(r):
                    if m.get("kind") == "internal":
                        continue
                    key = m["command"]
                    contract = m["contract"]
                    if key in seen:
                        continue
                    seen.add(key)
                    try:
                        user = {"tenant_id": t, "user_id": p}
                        inventory = (
                            await self.app.observer._read(
                                self.reader.payments_for_contract, t, contract
                            )
                            if hasattr(self.reader, "payments_for_contract")
                            else []
                        )
                        if inventory and all(x.get("version") == 2 for x in inventory):
                            # Acquire every independently incurred event in provider
                            # sequence, even before fulfillment. Already-booked rows
                            # are idempotent; new refunds invalidate earlier learning.
                            booked = {
                                v["provider_id"]: v
                                for v in self.repo.tenant_snapshot(t)["payment_receipts"].values()
                                if v["contract"] == contract and v["tenant"] == t
                            }
                            if booked == {x["provider_id"]: x for x in inventory}:
                                if await self._observed(
                                    t, contract, state=self.repo.tenant_snapshot(t)
                                ):
                                    continue
                            for event in inventory:
                                if (
                                    booked.get(event["provider_id"]) != event
                                    and event["acceptance"] is None
                                ):
                                    await self.commercial.reconcile(
                                        user, contract, event["provider_id"]
                                    )
                            if state["commands"][key][
                                "state"
                            ] == "succeeded" and await self.app.observer._read(
                                self.reader.acceptance, t, contract
                            ):
                                await self.commercial.reconcile(user, contract)
                            continue
                        if state["commands"][key]["state"] != "succeeded":
                            continue
                        acceptance = await self.app.observer._read(
                            self.reader.acceptance, t, contract
                        )
                        if not acceptance:
                            continue
                        # Idle maintenance of an already fully reconciled v1 settlement.
                        # Poll current mutable business records independently. No
                        # cached result may be used for a new allocation/effect.
                        if (
                            getattr(self.reader, "profile", None) == "configured-paper"
                            and len(inventory) == 1
                            and inventory[0].get("version") != 2
                        ):
                            from backend.core.execution.identity import identity

                            latest = self.repo.tenant_snapshot(t)
                            decision = latest["acceptances"].get(identity(t, contract))
                            paid = latest["payment_receipts"].get(
                                identity(t, inventory[0]["provider_id"])
                            )
                            terms = (
                                latest["commands"]
                                .get(key, {})
                                .get("intent", {})
                                .get("metadata", {})
                                .get("commercial_offer")
                            )
                            if (
                                decision
                                and paid == inventory[0]
                                and terms
                                and {k: v for k, v in decision.items() if k != "digest"}
                                == acceptance
                                and await self.app.observer._read(
                                    self.reader.opportunity, t, contract
                                )
                                == terms
                                and await self.app.observer._read(
                                    self.reader.payment, t, paid["provider_id"]
                                )
                                == paid
                                and await self.app.observer.completed_settlement_history(
                                    t, contract, latest, require_active=True
                                )
                            ):
                                continue
                        if await self._observed(t, contract, state=state):
                            continue
                        payment = self.reader.payment_for_contract(t, contract)
                        await self.commercial.reconcile(
                            {"tenant_id": t, "user_id": p},
                            contract,
                            payment["provider_id"] if payment else None,
                        )
                    except (HTTPException, ValueError, KeyError, TypeError) as exc:
                        self.app.trace.append(
                            {
                                "contract": contract,
                                "economic_reconciliation_pending": type(exc).__name__,
                            }
                        )

    async def derive_cold_trial(self, user, sid, slot, policy, source, state):
        """The enterprise itself notices a capability gap in a viable demand."""
        t, p = self.app.scope(user)
        strategy = policy.get("strategy", {})
        if (
            "auto_trial_priority" not in strategy
            or (await self.app.observer.qualification(t, "reviewer", "artifact:review"))["mode"]
            != "unqualified"
        ):
            return {}
        used = {
            r["intent"].get("metadata", {}).get("internal_offer", {}).get("identity")
            for r in state["commands"].values()
        }
        candidates = []
        for entry in source["offers"]:
            raw = self.reader.opportunity(t, entry["id"])
            if not isinstance(raw, dict):
                continue
            if raw.get("kind") == "learning" and raw.get("capability") == "reviewer":
                return {}
            if raw.get("kind") != "demand" or raw.get("goal") != entry["goal"]:
                continue
            binding = {
                "schedule": sid,
                "slot": slot,
                "demand": entry["id"],
                "terms_digest": fingerprint(raw),
                "strategy_digest": fingerprint(strategy),
                "market_digest": fingerprint(source),
                "priority": strategy["auto_trial_priority"],
            }
            term = trial_terms(self.reader, t, p, binding)
            if (
                not term
                or term["identity"] in used
                or term["expiry"] <= self.repo.now
                or term["liability_cents"]
                > min(policy["max_internal_liability_cents"], policy["max_offer_liability_cents"])
                or raw["max_price_cents"] - term["liability_cents"] - 50 < strategy["min_net_cents"]
            ):
                continue
            if not await strategic_goal(
                t, identity("cold-trial", sid, slot, entry["id"]), entry["goal"], strategy
            ):
                continue
            candidates.append(
                (
                    raw["max_price_cents"] - term["liability_cents"] - 50,
                    term["identity"],
                    binding,
                    term,
                )
            )
        if not candidates:
            return {}
        _, ref, binding, term = max(candidates, key=lambda x: (x[0], x[1]))
        return {ref: {"binding": binding, "terms": term}}

    async def acquire_demands(self, user, sid, slot, row, policy, source):
        from .commercial_application import expected_quote, OFFER_DRAFT
        from backend.database.session import SessionLocal
        from backend.database.models import Lead, Workforce

        t, p = self.app.scope(user)
        strategy = policy["strategy"]
        if "acquisition_cap_cents" not in strategy:
            return
        if not await self.app.observer.supports(t, "reviewer", "artifact:review"):
            return
        # Scope and present capacity are checked before consuming acquisition cost.
        self.app.grant(
            t,
            p,
            row["intent"],
            actor=row["metadata"]["agent_id"],
            binding=self.app.schedules.occurrence(t, sid, "scheduled", slot, p),
        )
        state = self.repo.tenant_snapshot(t)
        candidates = []
        for item in source["offers"]:
            raw = self.reader.opportunity(t, item["id"])
            if not isinstance(raw, dict) or raw.get("kind") != "demand":
                continue
            price = raw.get("max_price_cents")
            payload = {
                "operation": OFFER_DRAFT,
                "demand": item["id"],
                "terms_digest": fingerprint(raw),
                "price_cents": price,
            }
            draft = expected_quote(payload, self.reader, t, p)
            if (
                not draft
                or draft["goal"] != item["goal"]
                or raw["expiry"] <= self.repo.now
                or raw["liability_cents"] > policy["max_offer_liability_cents"]
            ):
                continue
            semantic = await strategic_criteria(
                t, identity("demand", sid, slot, item["id"]), item["goal"], strategy
            )
            if not semantic:
                continue
            native = row["intent"].get("execution") == "ile_economic_cycle"
            if native and any(x[2] > 10 for x in semantic):
                continue
            from backend.economy.treasury.experience import cohort_experience

            learned = await cohort_experience(
                state,
                self.reader,
                self.app.observer,
                t,
                p,
                fingerprint(item["goal"]),
                raw["liability_cents"],
                semantic_scope=semantic,
            )
            fraction = learned["collection_fraction"]
            expected = (
                price * fraction["numerator"] // fraction["denominator"] if fraction else price
            )
            if (
                learned["unresolved"]
                or expected - raw["liability_cents"] - 50 < strategy["min_net_cents"]
            ):
                continue
            with SessionLocal() as db:
                lead = (
                    db.query(Lead).filter_by(id=raw["lead_id"], tenant_id=t, created_by=p).first()
                )
                wf = (
                    db.query(Workforce)
                    .filter_by(id=raw["workforce_id"], tenant_id=t, is_active=True)
                    .first()
                )
                if not lead or not wf or len(wf.roles) * 100 != raw["liability_cents"]:
                    continue
                if native:
                    _, _, count, valid = self.app.workforce_roles(wf, wf.pipeline_type, True)
                    if (
                        not valid
                        or count != len(semantic)
                        or len({tuple(x[:2]) for x in semantic}) != count
                    ):
                        continue
            if native:
                # Do not buy a quote for a scope already known to lack inventory.
                for category, city, quantity in semantic:
                    gap = await asyncio.to_thread(
                        self.app.authorized_source_gap,
                        t,
                        p,
                        {
                            "category": category,
                            "city": city,
                            "quantity": quantity,
                            "capability": "researcher",
                        },
                        item["goal"],
                        row["metadata"]["agent_id"],
                        identity("demand", sid, slot, item["id"]),
                    )
                    if gap:
                        break
                else:
                    gap = None
                if gap:
                    continue
            candidates.append((expected - raw["liability_cents"] - 50, item["id"], raw))
        for _, ref, raw in sorted(candidates, key=lambda x: (-x[0], x[1])):
            state = self.repo.tenant_snapshot(t)
            previous = acquisition_key(state, t, p, sid, ref)
            if previous:
                q = self.commercial.quote_view(user, self.app.public(previous))
                previous_scope = state["commands"][previous]["intent"]["metadata"][
                    "strategy_acquisition"
                ]
                if previous_scope["slot"] != slot or previous_scope["strategy"] != strategy:
                    continue  # historic response is consumed through projection, never resubmitted
            else:
                from .workforce import Workforce

                capacity = Workforce.capacity_view(self.repo, state, t, p, [raw["workforce_id"]])
                if capacity is not None and not Workforce.fits_roles(
                    capacity["roles"].get(raw["workforce_id"]), capacity["free"]
                ):
                    continue
                incurred = [
                    r["intent"]
                    for r in state["commands"].values()
                    if r["principal"] == p
                    and r["intent"]
                    .get("metadata", {})
                    .get("strategy_acquisition", {})
                    .get("schedule")
                    == sid
                ]
                total = sum(i["paper_quote"]["max_cost_cents"] for i in incurred)
                n = sum(
                    i["metadata"]["strategy_acquisition"]["slot"] == slot
                    and i["effects"]["work"].get("operation") == OFFER_DRAFT
                    for i in incurred
                )
                available = PaperTreasury.spendable(state, t)
                if (
                    total + 50 > strategy["acquisition_cap_cents"]
                    or n >= strategy["max_quotes_per_slot"]
                    or available < raw["liability_cents"] + 50
                ):
                    continue
                binding = {
                    "schedule": sid,
                    "slot": slot,
                    "strategy": strategy,
                    "market_digest": fingerprint(source),
                    "demand": ref,
                    "terms_digest": fingerprint(raw),
                }
                q = self.commercial.create_quote(
                    user,
                    identity("strategy-quote", sid, ref),
                    ref,
                    raw["max_price_cents"],
                    row["metadata"]["agent_id"],
                    acquisition=binding,
                )
            if not q["draft"]:
                key = self.app.get(user, q["quote_id"])[0]
                await self.app.drain_one(key, t, "strategy-acquisition")
                q = self.commercial.quote_view(user, q["quote_id"])
            if not q["draft"]:
                raise HTTPException(409, "Independent strategy quote draft pending")
            if not q["response"]:
                q = self.commercial.submit_quote(user, q["quote_id"], q["draft_digest"], True)
                key = self.app.get(user, q["submission_id"])[0]
                await self.app.drain_one(key, t, "strategy-acquisition")
                q = self.commercial.quote_view(user, q["quote_id"])
            if not q["response"]:
                raise HTTPException(409, "Independent strategy quote response pending")

    async def fire(self, user, sid, slot, nominal_now, *, fault=False, lost_ack=False):
        t, p = self.app.scope(user)
        row = self.app.schedule_row(user, sid)
        policy = row["intent"].get("economic_cycle")
        if (
            not policy
            or not self.app.principal_lookup(t, p)
            or not self.app.agent_lookup(t, row["metadata"]["agent_id"])
        ):
            raise HTTPException(409, "Economic schedule, owner or agent unavailable")
        slot = self.app.schedules.utc_slot(slot)
        oid = self.app.schedules.occurrence(t, sid, "scheduled", slot, p)
        state = self.repo.tenant_snapshot(t)
        old = state["occurrences"].get(oid)
        if old:
            return self._projection(old, sid)
        native = row["intent"].get("execution") == "ile_economic_cycle"
        if not native:
            self.app.require_model()  # preserve previously bound model-dependent schedules
        if self.app.schedules.next_nominal(row) != slot:
            raise HTTPException(409, "Not the next nominal economic occurrence")
        history = occurrences(state, t, sid)
        strategy = policy.get("strategy")
        wide = portfolio(policy)
        mixed = policy.get("portfolio_version") == 3
        prior = None
        if not wide:
            previous = next((r for _, r in reversed(history) if r["command"]), None)
            prior = await self._observed(t, previous["economic"]["selected"]) if previous else None
            if previous and not prior:
                raise HTTPException(
                    409, "Previous economic outcome awaits independent verification"
                )
        raw_source = bounded_market(self.reader, t, p, policy, slot)
        if raw_source is None:
            raise HTTPException(409, "Independent market slot unavailable")
        if strategy and "acquisition_cap_cents" in strategy:
            await self.acquire_demands(user, sid, slot, row, policy, raw_source)
            state = self.repo.tenant_snapshot(t)
            history = occurrences(state, t, sid)
        derived = await self.derive_cold_trial(user, sid, slot, policy, raw_source, state)
        source, acquisitions = project_demand_market(
            state, self.reader, t, p, sid, raw_source, strategy, derived
        )
        if source is None:
            raise HTTPException(409, "Derived learning need unavailable")
        used = sum(r["economic"]["liability_cents"] for _, r in history)
        terms = {
            e["id"]: (
                derived[e["id"]]["terms"]
                if e["id"] in derived
                else self.reader.opportunity(t, e["id"])
            )
            for e in source["offers"]
        }
        internal_used = sum(r["economic"].get("internal_liability_cents", 0) for _, r in history)
        semantic_scopes = {}
        if strategy:
            for item in source["offers"]:
                semantic_scopes[item["id"]] = await strategic_criteria(
                    t, identity("strategy", sid, slot, item["id"]), item["goal"], strategy
                )
        limits = (
            basis(
                state,
                self.reader,
                t,
                p,
                policy,
                terms,
                used,
                internal_used,
                semantic_scopes,
                repo=self.repo,
            )
            if wide
            else None
        )
        from backend.database.session import SessionLocal
        from backend.database.models import Lead, Workforce

        candidates = []
        excluded = []
        resolved = {}
        with SessionLocal() as db:
            for entry in source["offers"]:
                ref = entry["id"]
                raw = terms[ref]
                try:
                    o = (
                        InternalOpportunity(**raw)
                        if mixed and isinstance(raw, dict) and "kind" in raw
                        else ReportOffer(**raw)
                    )
                except (TypeError, ValueError):
                    excluded.append({"id": ref, "eligible": False, "reason": "unavailable"})
                    continue
                inside = isinstance(o, InternalOpportunity)
                if strategy and not semantic_scopes.get(ref):
                    excluded.append(
                        {"id": ref, "eligible": False, "reason": "outside_strategy_service_scope"}
                    )
                    continue
                if (
                    o.tenant != t
                    or o.principal != p
                    or o.identity != ref
                    or o.goal_digest != fingerprint(entry["goal"])
                    or (not strategy and entry["goal"] not in policy["goals"])
                    or any(type(v) is not int or v <= 0 for v in (o.liability_cents, o.expiry))
                    or (
                        inside
                        and (
                            o.collectible_cents != 0
                            or (not strategy and entry["goal"] not in policy["internal_goals"])
                        )
                    )
                    or (
                        not inside
                        and (type(o.collectible_cents) is not int or o.collectible_cents <= 0)
                    )
                    or o.liability_cents > policy["max_offer_liability_cents"]
                    or used + o.liability_cents > policy["max_total_liability_cents"]
                ):
                    excluded.append(
                        {"id": ref, "eligible": False, "reason": "outside_cycle_scope_or_budget"}
                    )
                    continue
                lead = (
                    None
                    if inside
                    else db.query(Lead)
                    .filter(Lead.id == o.lead_id, Lead.tenant_id == t, Lead.created_by == p)
                    .first()
                )
                wf = (
                    db.query(Workforce)
                    .filter(
                        Workforce.id == o.workforce_id,
                        Workforce.tenant_id == t,
                        Workforce.is_active.is_(True),
                    )
                    .first()
                )
                if (not inside and not lead) or not wf or len(wf.roles) * 100 != o.liability_cents:
                    excluded.append(
                        {
                            "id": ref,
                            "eligible": False,
                            "reason": "unavailable_workforce_or_customer",
                        }
                    )
                    continue
                candidates.append(ref)
                resolved[ref] = (wf, lead, entry["goal"])
            proposal = await self.commercial.compare(
                user,
                candidates,
                state=state if wide else None,
                include_internal=mixed,
                semantic_scopes=semantic_scopes,
                derived_sources=derived,
            )
            proposal["alternatives"].extend(excluded)
            if strategy:
                for alternative in proposal["alternatives"]:
                    ref = alternative["id"]
                    if (
                        ref in resolved
                        and resolved[ref][1] is not None
                        and alternative.get("eligible")
                        and alternative["net"] < strategy["min_net_cents"]
                    ):
                        alternative.update(eligible=False, reason="below_owner_net_objective")
            selected = choice_members(proposal, terms, limits)
            if selected is None:
                raise HTTPException(409, "Inconsistent economic decision")
            if (
                not selected
                and (not wide or (limits[2] and limits[3]))
                and any(
                    x.get("experience", {}).get("unresolved")
                    or x.get("reason") in ("unavailable", "unavailable_workforce_or_customer")
                    for x in proposal["alternatives"]
                )
            ):
                raise HTTPException(409, "Commercial experience requires reconciliation")
            prepared = {}
            for ref in selected:
                wf, lead, goal = resolved[ref]
                q = (
                    next(
                        (
                            x.get("qualification")
                            for x in proposal["alternatives"]
                            if x["id"] == ref
                        ),
                        None,
                    )
                    if mixed
                    else None
                )
                if mixed and lead is None:
                    prepared[ref] = await self.app.admit_workforce(
                        user,
                        "internal:" + ref,
                        wf,
                        goal,
                        wf.pipeline_type,
                        None,
                        deliverable=(
                            "verified_report" if terms[ref]["capability"] == "reviewer" else None
                        ),
                        internal=terms[ref],
                        prepare_only=True,
                        qualification=q,
                        internal_source=derived.get(ref, {}).get("binding"),
                        native_plan=native,
                    )
                else:
                    prepared[ref] = await self.commercial.admit(
                        user,
                        wf,
                        lead,
                        goal,
                        ref,
                        prepare_only=True,
                        qualification=q,
                        semantic_scope=semantic_scopes.get(ref),
                        native_plan=native,
                    )
        choice = {
            "source": source,
            "state_digest": limits[0] if wide else fingerprint(state),
            "terms": terms,
            "selected": selected,
            "proposal": proposal,
            "prepared": prepared,
            "used_liability_cents": used,
            "previous_outcome": prior,
        }
        if strategy:
            choice["semantic_scopes"] = semantic_scopes
        if derived:
            choice["derived_trials"] = derived
        if strategy and "acquisition_cap_cents" in strategy:
            choice.update(source_input=raw_source, acquisitions=acquisitions)
        result = self.app.schedules.submit(
            t,
            sid,
            p,
            "scheduled",
            slot,
            row["revision"],
            row["intent"],
            self.app.grant(t, p, row["intent"], actor=row["metadata"]["agent_id"], binding=oid),
            nominal_now=nominal_now,
            economic=choice,
            fault=fault,
            lost_ack=lost_ack,
        )
        if result is None:
            raise HTTPException(409, "Economic occurrence held; retry current nominal slot")
        return self._projection(self.repo.tenant_snapshot(t)["occurrences"][oid], sid)

    def _projection(self, row, sid):
        d = row["economic"]
        if d.get("portfolio_version") in (2, 3):
            return {
                "job_id": sid,
                "mission_id": None,
                "mission_ids": [self.app.public(m["command"]) for m in members(row)],
                "decision": d["selected"],
                "message": "Portfolio occurrence recorded",
            }
        return {
            "job_id": sid,
            "mission_id": self.app.public(row["command"]) if row["command"] else None,
            "decision": d["selected"],
            "message": "Economic occurrence recorded",
        }

    def history(self, user, sid, *, state=None):
        t, p = self.app.scope(user)
        state = self.repo.tenant_snapshot(t) if state is None else state
        job = state["schedules"].get(identity(t, sid))
        if (
            not job
            or job["principal"] != p
            or job["deleted"]
            or "economic_cycle" not in job["intent"]
        ):
            raise HTTPException(404, "Not an economic schedule")
        rows = []
        for oid, r in occurrences(state, t, sid):
            d = r["economic"]
            ms = members(r)
            views = []
            for m in ms:
                if m.get("kind") == "internal":
                    row = state["commands"][m["command"]]
                    views.append(
                        {
                            "run_id": self.app.public(m["command"]),
                            "status": row["state"],
                            "recognized_revenue_cents": 0,
                        }
                    )
                else:
                    views.append(self.commercial.view(user, m["contract"], state=state))
            if d.get("portfolio_version") in (2, 3):
                detail = [
                    {
                        "contract": m.get("contract"),
                        "run_id": v["run_id"],
                        "status": v["status"],
                        "liability_cents": m["liability_cents"],
                        "recognized_revenue_cents": v["recognized_revenue_cents"],
                    }
                    for m, v in zip(ms, views)
                ]
                if d.get("portfolio_version") == 3:
                    for m, part in zip(ms, detail):
                        part.update(work=m["work"], kind=m["kind"])
                terminal = {
                    "settled",
                    "closed_adjusted",
                    "customer_declined",
                    "cancelled",
                    "failed",
                    "succeeded",
                }
                status = (
                    "no_action"
                    if not views
                    else "reconciled" if all(v["status"] in terminal for v in views) else "pending"
                )
                public = dict(d)
                public["exposure_before"] = {
                    k: v for k, v in d["exposure_before"].items() if k != "busy_workforce_digests"
                }
                rows.append(
                    {
                        "slot": json.loads(oid)[3],
                        "sequence": r["sequence"],
                        "decision": public,
                        "run_id": None,
                        "members": detail,
                        "status": status,
                        "recognized_revenue_cents": sum(
                            v["recognized_revenue_cents"] for v in views
                        ),
                    }
                )
            else:
                v = views[0] if views else None
                rows.append(
                    {
                        "slot": json.loads(oid)[3],
                        "sequence": r["sequence"],
                        "decision": d,
                        "run_id": self.app.public(r["command"]) if r["command"] else None,
                        "status": v["status"] if v else "no_action",
                        "recognized_revenue_cents": v["recognized_revenue_cents"] if v else 0,
                    }
                )
        return {
            "mode": "paper",
            "schedule": sid,
            "policy": job["intent"]["economic_cycle"],
            "occurrences": rows,
            "revision": job["revision"],
            "strategy_history": job.get("strategy_history", []),
            "committed_liability_cents": sum(r["decision"]["liability_cents"] for r in rows),
        }
