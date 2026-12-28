"""Bounded fixture economic decision consumer of actual verified ILE relations.
Proposes work only; existing grant/admission and reserve remain separate owners.
"""

from dataclasses import dataclass, asdict
from .paper import PaperTreasury, positive_int


@dataclass(frozen=True)
class Opportunity:
    identity: str
    tenant: str
    category: str
    capability: str
    collectible_cents: int
    liability_cents: int
    expiry: int


class Allocation:
    def __init__(self, repo, observer):
        self.repo = repo
        self.observer = observer

    @staticmethod
    def select_portfolio(
        alternatives,
        terms=None,
        *,
        capacity=50000,
        max_members=1,
        busy_workforces=(),
        internal_capacity=None,
        resources=None
    ):
        """One grouped selection: commercial net and separately bounded internal
        priority. The historical width-one and v2 wire formats remain unchanged.
        v3 lexicographically prefers conservative paid net, then independently
        valued internal work; it never converts priority into money.
        """
        if terms is None:
            return max(
                (a for a in alternatives if a["eligible"]), key=lambda x: (x["net"], x["id"])
            )["id"]
        mixed = internal_capacity is not None
        if (
            type(capacity) is not int
            or not 0 <= capacity <= 50000
            or type(max_members) is not int
            or not 0 <= max_members <= 8
            or (
                mixed
                and (type(internal_capacity) is not int or not 0 <= internal_capacity <= 50000)
            )
        ):
            raise ValueError("portfolio bounds")
        groups = {}
        seen = set()
        busy = set(busy_workforces)
        dimensions = sorted(resources["free"]) if resources is not None else []
        free = tuple(resources["free"][r] for r in dimensions) if resources is not None else ()
        for a in alternatives:
            oid = a["id"]
            if oid == "no_action":
                continue
            if oid in seen:
                raise ValueError("duplicate allocation alternative")
            seen.add(oid)
            if not a["eligible"]:
                continue
            term = terms.get(oid)
            if not isinstance(term, dict) or type(a["net"]) is not int:
                raise ValueError("unbound eligible alternative")
            cost, wf = term["liability_cents"], term["workforce_id"]
            if type(cost) is not int or cost <= 0 or not isinstance(wf, str) or not wf:
                raise ValueError("invalid portfolio term")
            inside = term.get("kind") in ("research", "learning", "improvement")
            if inside and (not mixed or type(a.get("priority")) is not int or a["priority"] <= 0):
                continue
            if wf in busy or cost > capacity or (not inside and a["net"] <= 0):
                continue
            vector = ()
            if resources is not None:
                from backend.core.execution.workforce import Workforce

                roles = resources["roles"].get(wf)
                if not Workforce.fits_roles(roles, resources["free"]):
                    continue
                vector = tuple(roles.get(r, 0) for r in dimensions)
            groups.setdefault(wf, []).append(
                (
                    oid,
                    cost,
                    0 if inside else a["net"],
                    a["priority"] if inside else 0,
                    cost if inside else 0,
                    vector,
                )
            )
        # Shared dynamic program groups exclusive workforces and accounts for
        # cash and separate internal-investment ceilings; no second optimizer.
        dp = {(0, 0, 0, (0,) * len(dimensions)): (0, 0, ())}
        for wf in sorted(groups):
            nxt = dict(dp)
            for (n, paid, internal, occupied), (net, priority, ids) in dp.items():
                if n >= max_members:
                    continue
                for oid, amount, score, benefit, spend, vector in sorted(groups[wf]):
                    usage = tuple(a + b for a, b in zip(occupied, vector))
                    k = (n + 1, paid + amount, internal + spend, usage)
                    if (
                        k[1] > capacity
                        or k[2] > (internal_capacity if mixed else 0)
                        or any(a > b for a, b in zip(usage, free))
                    ):
                        continue
                    v = (net + score, priority + benefit, tuple(sorted((*ids, oid))))
                    if k not in nxt or v > nxt[k]:
                        nxt[k] = v
            dp = nxt
        (n, amount, internal, usage), (net, priority, ids) = max(
            dp.items(), key=lambda item: (item[1][0], item[1][1], -item[0][1], item[1][2])
        )
        result = {
            "selected": list(ids),
            "liability_cents": amount,
            "net_cents": net,
            "capacity_cents": capacity,
            "max_members": max_members,
            "busy_workforces": sorted(busy),
        }
        if resources is not None:
            result["role_reservations"] = dict(zip(dimensions, usage))
            result["role_capacity_before"] = dict(resources["free"])
        if mixed:
            result.update(
                paid_net_cents=net,
                net_cents=net - internal,
                internal_liability_cents=internal,
                internal_priority=priority,
                internal_capacity_cents=internal_capacity,
            )
        return result

    async def propose(
        self,
        tenant,
        opportunities,
        *,
        state=None,
        bind_qualification=False,
        semantic_scopes=None,
        derived_sources=None
    ):
        state = self.repo.tenant_snapshot(tenant) if state is None else state
        available = PaperTreasury.spendable(state, tenant)
        alternatives = [
            {"id": "no_action", "net": 0, "eligible": True, "reason": "preserve_reserve"}
        ]
        cohorts = {}
        for o in opportunities:
            derived = (derived_sources or {}).get(o.identity)
            if derived:
                from backend.core.execution.economic_cycle import trial_terms

                source = trial_terms(
                    self.repo.proof_reader, tenant, o.principal, derived["binding"]
                )
            else:
                source = self.repo.proof_reader.opportunity(tenant, o.identity)
            if isinstance(o, InternalOpportunity):
                valid = (
                    source == opportunity_terms(o)
                    and o.tenant == tenant
                    and o.collectible_cents == 0
                    and positive_int(o.liability_cents)
                    and o.liability_cents <= available
                    and positive_int(o.priority)
                    and o.expiry > self.repo.now
                    and o.kind in ("research", "learning", "improvement")
                    and (
                        o.capability == "researcher"
                        or (o.capability == "reviewer" and o.category == "artifact:review")
                    )
                    and o.currency == "paper:USD"
                )
                # A learning opportunity is trial-only. Existing governance
                # must explicitly permit it before canonical admission.
                learned = valid and (
                    o.kind == "learning"
                    or await self.observer.supports(tenant, o.capability, o.category)
                )
                alt = {
                    "id": o.identity,
                    "net": -o.liability_cents,
                    "priority": o.priority,
                    "kind": o.kind,
                    "eligible": bool(learned),
                    "reason": (
                        "authorized_trial_required"
                        if learned and o.kind == "learning"
                        else (
                            "verified_internal_capability"
                            if learned
                            else "unsupported_or_infeasible"
                        )
                    ),
                }
                if bind_qualification and valid:
                    q = (
                        {
                            "mode": "trial",
                            "capability": o.capability,
                            "category": o.category,
                            "dependencies": [],
                        }
                        if o.kind == "learning"
                        else await self.observer.qualification(tenant, o.capability, o.category)
                    )
                    alt["qualification"] = q
                    alt["eligible"] = q["mode"] in ("qualified", "trial")
                alternatives.append(alt)
                continue
            valid = (
                source == opportunity_terms(o)
                and o.tenant == tenant
                and positive_int(o.collectible_cents)
                and positive_int(o.liability_cents)
                and o.expiry > self.repo.now
                and o.liability_cents <= available
                and o.collectible_cents > o.liability_cents
            )
            requirement = o.required_proof if isinstance(o, ReportOffer) else None
            q = None
            if valid and (bind_qualification or requirement is not None):
                if requirement is None:
                    q = await self.observer.qualification(tenant, o.capability, o.category)
                else:
                    q = await self.observer.qualification(
                        tenant, o.capability, o.category, required_proof=requirement
                    )
            learned = valid and (
                q["mode"] == "qualified"
                if q is not None
                else await self.observer.supports(tenant, o.capability, o.category)
            )
            alternative = {
                "id": o.identity,
                "net": o.collectible_cents - o.liability_cents,
                "eligible": bool(learned),
                "reason": "verified_capability" if learned else "unsupported_or_infeasible",
            }
            if q is not None:
                alternative["qualification"] = q
                if requirement is not None and not learned:
                    alternative["reason"] = "required_proof_" + q["mode"]
            if isinstance(o, ReportOffer) and valid:
                from .experience import cohort_experience

                semantic = (semantic_scopes or {}).get(o.identity)
                key = (o.principal, o.goal_digest, o.liability_cents)
                cache_key = (*key, tuple(tuple(x) for x in semantic) if semantic else None)
                if cache_key not in cohorts:
                    cohorts[cache_key] = await cohort_experience(
                        state,
                        self.repo.proof_reader,
                        self.observer,
                        tenant,
                        *key,
                        semantic_scope=semantic
                    )
                experience = cohorts[cache_key]
                fraction = experience["collection_fraction"]
                # Empirical scenario adjustment, not a guaranteed forecast. Never reduce the
                # actual approved liability and never count expected income as available cash.
                projected = (
                    o.collectible_cents * fraction["numerator"] // fraction["denominator"]
                    if fraction
                    else o.collectible_cents
                )
                alternative.update(
                    experience=experience,
                    quoted_net_cents=alternative["net"],
                    projected_collection_cents=projected,
                    net=projected - o.liability_cents,
                )
                if experience["unresolved"]:
                    alternative.update(
                        eligible=False, reason="commercial_evidence_reconciliation_required"
                    )
                elif learned and fraction:
                    alternative.update(
                        eligible=alternative["net"] > 0,
                        reason=(
                            "experience_adjusted"
                            if alternative["net"] > 0
                            else "experience_not_economic"
                        ),
                    )
                elif learned:
                    alternative["reason"] = "bounded_cold_opportunity"
            alternatives.append(alternative)
        selected = self.select_portfolio(alternatives)
        return {
            "selected": selected,
            "available": available,
            "alternatives": alternatives,
            "proposal_only": True,
        }


@dataclass(frozen=True)
class ReportOffer(Opportunity):
    """Independent fixture customer's bounded report terms; no live purchase or sale."""

    principal: str
    lead_id: str
    workforce_id: str
    goal_digest: str
    currency: str
    required_proof: dict | None = None
    service_classification: str | None = None

    def __post_init__(self):
        from backend.observation.verified_outcome import valid_required_proof

        if self.required_proof is not None and not valid_required_proof(self.required_proof):
            raise ValueError("Invalid independent proof requirement")
        if self.service_classification is not None:
            from backend.observation.verified_outcome import valid_service_classification

            if not valid_service_classification(self.service_classification):
                raise ValueError("Invalid independent service classification")


def opportunity_terms(opportunity):
    """Preserve legacy source bytes when no additional proof is required."""
    terms = asdict(opportunity)
    if isinstance(opportunity, ReportOffer):
        for optional in ("required_proof", "service_classification"):
            if terms[optional] is None:
                terms.pop(optional)
    return terms


@dataclass(frozen=True)
class InternalOpportunity(Opportunity):
    """Noncommercial work is an actual capped investment of shared capacity.
    Priority is a declared noncash ordering value, never collectible cash.
    """

    principal: str
    workforce_id: str
    goal_digest: str
    kind: str
    priority: int
    currency: str
