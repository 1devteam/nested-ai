"""Synthetic paper treasury; one transaction with canonical command state.

No live money, provider credentials, conversion of virtual credits, or real settlement.
All values are integer minor units in a fixture USD book. Every journal is balanced.
"""

from __future__ import annotations
from typing import Any
from backend.core.execution.identity import identity as key


def positive_int(n):
    return type(n) is int and n >= 0


class PaperTreasury:
    """Only the paper book owner mutates journals and reservations."""

    @staticmethod
    def balance(db, tenant):
        return sum(
            j["postings"].get("cash", 0)
            for j in db.get("journals", {}).values()
            if j["tenant"] == tenant
        )

    @staticmethod
    def reserved(db, tenant):
        return sum(
            r["remaining"]
            for r in db.get("reservations", {}).values()
            if r["tenant"] == tenant and r["open"]
        )

    @classmethod
    def spendable(cls, db, tenant):
        book = db["books"].get(key(tenant, "paper:USD"))
        restricted = -sum(
            j["postings"].get("unearned", 0)
            for j in db.get("journals", {}).values()
            if j["tenant"] == tenant
        )
        return (
            cls.balance(db, tenant) - cls.reserved(db, tenant) - book["floor"] - max(0, restricted)
            if book
            else 0
        )

    @staticmethod
    def journal(db, tenant, reference, postings):
        if (
            not postings
            or any(type(v) is not int for v in postings.values())
            or sum(postings.values()) != 0
        ):
            return False
        k = key(tenant, reference)
        row = {"tenant": tenant, "book": "paper:USD", "reference": reference, "postings": postings}
        old = db["journals"].get(k)
        if old is not None:
            return old == row
        db["journals"][k] = row
        return True

    @classmethod
    def genesis(cls, db, tenant, floor):
        if not positive_int(floor) or floor > 50000 or key(tenant, "paper:USD") in db["books"]:
            return None
        db["books"][key(tenant, "paper:USD")] = {
            "tenant": tenant,
            "currency": "USD",
            "mode": "paper",
            "floor": floor,
        }
        return cls.journal(db, tenant, "genesis", {"cash": 50000, "capital": -50000})

    @classmethod
    def reserve(cls, db, command, tenant, intent):
        """Stage maximum liability during the existing Admission transaction."""
        quote = intent.get("paper_quote")
        if quote is None:
            if "paper_parent" in intent:
                parent = intent["paper_parent"]
                r = db["reservations"].get(parent)
                return bool(
                    r
                    and r["tenant"] == tenant
                    and r["open"]
                    and intent.get("parent") == parent
                    and positive_int(intent.get("cap"))
                    and intent["cap"] <= r["authorized"]
                )
            return True
        if (
            not isinstance(quote, dict)
            or set(quote) != {"book", "max_cost_cents"}
            or quote["book"] != "paper:USD"
            or not positive_int(quote["max_cost_cents"])
            or "paper_parent" in intent
            or intent.get("parent") is not None
        ):
            return False
        amount = quote["max_cost_cents"]
        if key(tenant, "paper:USD") not in db["books"] or amount > cls.spendable(db, tenant):
            return False
        db["reservations"][command] = {
            "tenant": tenant,
            "authorized": amount,
            "remaining": amount,
            "open": True,
            "used": {},
        }
        return True

    @classmethod
    def charge(cls, db, command, receipt):
        """Charge only provider-verified actual usage, inside receipt transaction."""
        row = db["commands"][command]
        intent = row["intent"]
        amount = receipt.cost_cents
        reservation = intent.get("paper_parent", command)
        r = db["reservations"].get(reservation)
        if r is None:
            return amount == 0
        if not r["open"] or r["tenant"] != row["tenant"] or amount > r["remaining"]:
            return False
        used = r["used"].get(command, 0)
        if "paper_parent" in intent and used + amount > intent["cap"]:
            return False
        if not cls.journal(
            db, row["tenant"], "usage:" + receipt.provider_id, {"cash": -amount, "expense": amount}
        ):
            return False
        r["remaining"] -= amount
        r["used"][command] = used + amount
        return True

    @staticmethod
    def release(db, command):
        r = db["reservations"].get(command)
        if r is not None:
            r["open"] = False
            r["remaining"] = 0

    @classmethod
    def settle_payment(cls, db, tenant, contract, receipt, acceptance):
        """Payment receipt is independent from a completed command; never estimate income."""
        if (
            receipt["tenant"] != tenant
            or receipt["contract"] != contract
            or receipt["book"] != "paper:USD"
            or receipt["acceptance"] != acceptance
            or not positive_int(receipt["amount_cents"])
            or receipt["status"] != "SETTLED"
        ):
            return False
        return cls.journal(
            db,
            tenant,
            "payment:" + receipt["provider_id"],
            {"cash": receipt["amount_cents"], "revenue": -receipt["amount_cents"]},
        )

    @classmethod
    def commercial_event(cls, db, tenant, receipt):
        """Post a separately classified verified provider event. No new ledger.
        Cash acquired as an advance remains an unearned refundable obligation.
        """
        n = receipt["amount_cents"]
        kind = receipt["kind"]
        if type(n) is not int or n <= 0:
            return False
        if kind == "advance":
            postings = {"cash": n, "unearned": -n}
        elif kind == "payment":
            postings = {"cash": n, "revenue": -n}
        elif kind == "refund":
            postings = {"cash": -n, ("revenue" if receipt["acceptance"] else "unearned"): n}
        else:
            return False
        return cls.journal(db, tenant, "payment:" + receipt["provider_id"], postings)

    @classmethod
    def earn_advance(cls, db, tenant, contract, acceptance, amount):
        if not positive_int(amount):
            return False
        if not amount:
            return True
        return cls.journal(
            db,
            tenant,
            "earn:" + contract + ":" + acceptance,
            {"unearned": amount, "revenue": -amount},
        )
