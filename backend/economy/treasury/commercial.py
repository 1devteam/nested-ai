"""Candidate accepts independent customer/provider evidence, never mission status alone."""

from .paper import PaperTreasury, key, positive_int
from backend.core.execution.identity import fingerprint


class CommercialSettlement:
    def __init__(self, repo):
        self.repo = repo

    def accept(self, tenant, principal, command, contract):
        def stage(db):
            row = db["commands"].get(command)
            p = self.repo.proof_reader.acceptance(tenant, contract)
            if not isinstance(p, dict) or set(p) != {
                "tenant",
                "contract",
                "command",
                "artifact",
                "amount_cents",
                "status",
            }:
                return None
            artifact = row["acceptance"] if row else None
            if row and row["intent"].get("metadata", {}).get("commercial_offer"):
                from backend.core.execution.artifacts import reviewed_report

                terms = row["intent"]["metadata"]["commercial_offer"]
                result = reviewed_report(db, command, self.repo.proof_reader, tenant, principal)
                if not result or self.repo.proof_reader.opportunity(tenant, contract) != terms:
                    return None
                artifact = result[0]["artifact_digest"]
            if (
                not row
                or (row["tenant"], row["principal"]) != (tenant, principal)
                or row["state"] != "succeeded"
                or not p
                or p["status"]
                not in (
                    ("ACCEPTED", "REJECTED")
                    if row["intent"].get("metadata", {}).get("commercial_offer")
                    else ("ACCEPTED",)
                )
                or p["tenant"] != tenant
                or p["contract"] != contract
                or p["command"] != command
                or p.get("artifact") != artifact
                or not positive_int(p.get("amount_cents"))
                or p["amount_cents"] <= 0
                or row["intent"].get("commercial")
                != {"contract": contract, "amount_cents": p["amount_cents"]}
            ):
                return None
            k = key(tenant, contract)
            value = {**p, "digest": fingerprint(p)}
            old = db["acceptances"].get(k)
            if old:
                return True if old == value else None
            db["acceptances"][k] = value
            payments = book_events(db, tenant, contract)
            if value["status"] == "ACCEPTED" and payments:
                if any(x.get("version") != 2 for x in payments):
                    return None
                if not all(
                    self.repo.proof_reader.payment(tenant, x["provider_id"]) == x for x in payments
                ):
                    return None
                advance = sum(
                    x["amount_cents"] * (1 if x["kind"] == "advance" else -1) for x in payments
                )
                if not PaperTreasury.earn_advance(db, tenant, contract, value["digest"], advance):
                    return None
            return True

        return bool(self.repo.transact(stage, scope=("payment", tenant)))

    def settle(self, tenant, principal, contract, rid, fault=False):
        def stage(db):
            a = db["acceptances"].get(key(tenant, contract))
            p = self.repo.proof_reader.payment(tenant, rid)
            if isinstance(p, dict) and p.get("version") == 2:
                return self.stage_event(db, tenant, principal, contract, rid, p)
            if (
                not a
                or a["status"] != "ACCEPTED"
                or not p
                or db["commands"][a["command"]]["principal"] != principal
                or p.get("amount_cents") != a["amount_cents"]
                or p.get("provider_id") != rid
                or set(p)
                != {
                    "tenant",
                    "contract",
                    "acceptance",
                    "amount_cents",
                    "book",
                    "provider_id",
                    "status",
                }
            ):
                return None
            k = key(tenant, rid)
            old = db["payment_receipts"].get(k)
            if old:
                return True if old == p else None
            if any(
                v["tenant"] == tenant and v["contract"] == contract
                for v in db["payment_receipts"].values()
            ):
                return None
            if self.repo.proof_reader.acceptance(tenant, contract) != {
                k: v for k, v in a.items() if k != "digest"
            }:
                return None
            row = db["commands"][a["command"]]
            if row["intent"].get("metadata", {}).get("commercial_offer"):
                from backend.core.execution.artifacts import reviewed_report

                report = reviewed_report(
                    db, a["command"], self.repo.proof_reader, tenant, principal
                )
                if not report or report[0]["artifact_digest"] != a["artifact"]:
                    return None
            if not PaperTreasury.settle_payment(db, tenant, contract, p, a["digest"]):
                return None
            db["payment_receipts"][k] = p
            return True

        return bool(self.repo.transact(stage, fault, scope=("payment", tenant)))

    def stage_event(self, db, t, principal, contract, rid, p):
        allowed = {
            "version",
            "tenant",
            "contract",
            "provider_id",
            "amount_cents",
            "status",
            "book",
            "kind",
            "sequence",
            "payee",
            "acceptance",
            "reference",
        }
        if (
            set(p) != allowed
            or p["version"] != 2
            or (p["tenant"], p["contract"], p["provider_id"], p["book"], p["status"], p["payee"])
            != (t, contract, rid, "paper:USD", "SETTLED", "1devteam-fixture")
            or type(p["sequence"]) is not int
            or p["sequence"] <= 0
            or type(p["amount_cents"]) is not int
            or p["amount_cents"] <= 0
            or p["kind"] not in ("advance", "payment", "refund")
        ):
            return None
        commands = [
            r
            for r in db["commands"].values()
            if r["tenant"] == t
            and r["principal"] == principal
            and r["intent"].get("commercial", {}).get("contract") == contract
        ]
        if len(commands) != 1:
            return None
        row = commands[0]
        terms = row["intent"].get("metadata", {}).get("commercial_offer")
        if not terms or self.repo.proof_reader.opportunity(t, contract) != terms:
            return None
        old = db["payment_receipts"].get(key(t, rid))
        if old:
            return True if old == p else None
        events = book_events(db, t, contract)
        if any(
            x.get("version") != 2 or self.repo.proof_reader.payment(t, x["provider_id"]) != x
            for x in events
        ):
            return None
        if p["sequence"] != len(events) + 1:
            return None
        a = db["acceptances"].get(key(t, contract))
        accepted = a["digest"] if a and a["status"] == "ACCEPTED" else None
        if a and self.repo.proof_reader.acceptance(t, contract) != {
            k: v for k, v in a.items() if k != "digest"
        }:
            return None
        n = p["amount_cents"]
        kind = p["kind"]
        # Provider chronology is independent of the order we acquire receipts.
        # A late pre-acceptance advance is real fixture cash, even when the
        # customer acceptance is already durably reconciled.
        early = p["acceptance"] is None
        if (kind == "advance" and not early) or (kind == "payment" and not accepted):
            return None
        if not early and p["acceptance"] != accepted:
            return None
        if kind == "payment" and early:
            return None
        if kind == "refund":
            original = next(
                (
                    x
                    for x in events
                    if x["provider_id"] == p["reference"] and x["kind"] in ("advance", "payment")
                ),
                None,
            )
            if not original or (early and original["kind"] != "advance"):
                return None
            returned = sum(
                x["amount_cents"]
                for x in events
                if x["kind"] == "refund" and x["reference"] == p["reference"]
            )
            if n + returned > original["amount_cents"]:
                return None
        elif p["reference"] is not None:
            return None
        net = sum(x["amount_cents"] * (-1 if x["kind"] == "refund" else 1) for x in events)
        if kind != "refund" and net + n > terms["collectible_cents"]:
            return None
        if not PaperTreasury.commercial_event(db, t, p):
            return None
        if accepted and early and kind in ("advance", "refund"):
            adjustment = n if kind == "advance" else -n
            if not PaperTreasury.journal(
                db,
                t,
                "earn-event:" + contract + ":" + accepted + ":" + rid,
                {"unearned": adjustment, "revenue": -adjustment},
            ):
                return None
        db["payment_receipts"][key(t, rid)] = p
        return True


def book_events(db, tenant, contract):
    return sorted(
        (
            x
            for x in db["payment_receipts"].values()
            if (x["tenant"], x["contract"]) == (tenant, contract)
        ),
        key=lambda x: x.get("sequence", 1),
    )


def event_summary(db, reader, t, contract):
    """Independent provider readback and immutable journal projection of v2 cash.
    Does not assert an external real account or synthesize a payment receipt.
    """
    events = book_events(db, t, contract)
    if not events or any(x.get("version") != 2 for x in events):
        return None
    prior = 0
    collected = 0
    refunded = 0
    earned = 0
    unearned = 0
    a = db["acceptances"].get(key(t, contract))
    for i, x in enumerate(events, 1):
        if x["sequence"] != i or reader.payment(t, x["provider_id"]) != x:
            return None
        n = x["amount_cents"]
        kind = x["kind"]
        accounts = (
            {"cash": n, "unearned": -n}
            if kind == "advance"
            else (
                {"cash": n, "revenue": -n}
                if kind == "payment"
                else {"cash": -n, ("revenue" if x["acceptance"] else "unearned"): n}
            )
        )
        j = db["journals"].get(key(t, "payment:" + x["provider_id"]))
        if not j or j["postings"] != accounts:
            return None
        if kind == "refund":
            refunded += n
        else:
            collected += n
        earned -= accounts.get("revenue", 0)
        unearned -= accounts.get("unearned", 0)
    if a and a["status"] == "ACCEPTED":
        recognition = db["journals"].get(key(t, "earn:" + contract + ":" + a["digest"]))
        if recognition:
            p = recognition["postings"]
            n = p.get("unearned", 0)
            if p != {"unearned": n, "revenue": -n} or n < 0:
                return None
            unearned -= n
            earned += n
        # Late recognition entries may only reference matching independent events.
        for x in events:
            adjustment = db["journals"].get(
                key(t, "earn-event:" + contract + ":" + a["digest"] + ":" + x["provider_id"])
            )
            if adjustment:
                if x["acceptance"] is not None or x["kind"] not in ("advance", "refund"):
                    return None
                n = x["amount_cents"] * (1 if x["kind"] == "advance" else -1)
                if adjustment["postings"] != {"unearned": n, "revenue": -n}:
                    return None
                unearned -= n
                earned += n
    if unearned < 0 or earned < 0 or collected - refunded != earned + unearned:
        return None
    return {
        "gross_collected_cents": collected,
        "refund_cents": refunded,
        "net_collected_cents": collected - refunded,
        "earned_cents": earned,
        "unearned_cents": unearned,
        "payee": "1devteam-fixture",
        "real_income_verified": False,
        "event_ids": [x["provider_id"] for x in events],
    }


def verified_closure(reader, tenant, contract, decision, events):
    """One common independently closed inventory contract for evidence and views."""
    if not decision or decision["status"] != "ACCEPTED":
        return None
    closure = (
        reader.financial_closure(tenant, contract) if hasattr(reader, "financial_closure") else None
    )
    expected = {
        "tenant": tenant,
        "contract": contract,
        "acceptance": decision["digest"],
        "status": "CLOSED",
        "inventory_digest": fingerprint(sorted(events, key=lambda x: x["sequence"])),
    }
    return (
        closure
        if closure
        and {k: v for k, v in closure.items() if k != "closure_id"} == expected
        and closure.get("closure_id") == fingerprint(expected)
        else None
    )
