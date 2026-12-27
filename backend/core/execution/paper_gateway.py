"""Configured paper-only transport. No network or financial authority of its own.

The other service provides independent paper inventory and immutable receipts.
This adapter does not synthesize facts, grant permission or persist business state.
"""

from pathlib import Path
from urllib.parse import urlsplit
import json
import re
import stat
import os
import httpx
from .contracts import ProviderReceipt
from .identity import fingerprint


class PaperUnavailable(RuntimeError):
    pass


def loopback_origin(value):
    """Only a literal, explicit loopback origin; no DNS, credentials or redirects."""
    try:
        u = urlsplit(value)
        if (
            u.scheme != "http"
            or u.hostname not in ("127.0.0.1", "::1")
            or not u.port
            or u.username is not None
            or u.password is not None
            or u.path not in ("", "/")
            or u.query
            or u.fragment
        ):
            raise ValueError
        return value.rstrip("/")
    except (TypeError, ValueError):
        raise ValueError("Explicit loopback HTTP origin required") from None


class PaperGateway:
    fixture_only = True
    profile = "configured-paper"
    MAX_RESPONSE = 2_000_000

    def __init__(self, url, credential_file, tenants, *, public_source=None, website_source=None):
        self.url = loopback_origin(url)
        self.path = Path(credential_file)
        self.public_source = public_source
        self.website_source = website_source
        self.source_mode = public_source.mode if public_source else "fixture"
        self.tenants = frozenset(tenants)
        if not self.tenants:
            raise ValueError("Explicit paper tenant scope required")
        self.credentials()
        self.client = httpx.Client(timeout=3.0, trust_env=False, follow_redirects=False)

    def close(self):
        self.client.close()
        if self.public_source:
            self.public_source.close()
        if self.website_source:
            self.website_source.close()

    def source_for(self, criteria):
        if isinstance(criteria, dict) and "website" in criteria:
            return (
                self.website_source.mode
                if self.website_source and self.website_source.allows(criteria)
                else None
            )
        if self.public_source:
            return self.source_mode if self.public_source.supports(criteria) else None
        return self.source_mode

    def supports_research(self, criteria):
        return self.source_for(criteria) is not None

    def research_records(self, t, criteria, limit):
        if t not in self.tenants:
            raise PaperUnavailable("Paper tenant unavailable")
        if self.website_source and self.source_for(criteria) == self.website_source.mode:
            return self.website_source.discover(t, criteria, limit)
        if isinstance(criteria, dict) and "website" in criteria:
            raise PaperUnavailable("Public document scope not enabled")
        if self.public_source:
            return self.public_source.discover(t, criteria, limit)
        return [
            r
            for r in self.records(t)
            if (r["category"], r["city"]) == (criteria["category"], criteria["city"])
        ][:limit]

    def credentials(self):
        try:
            with os.fdopen(
                os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
            ) as source:
                info = os.fstat(source.fileno())
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_uid != os.geteuid()
                    or info.st_mode & 0o077
                    or info.st_size > 65536
                ):
                    raise ValueError
                value = json.loads(source.read(65537))
            if (
                not isinstance(value, dict)
                or set(value) != self.tenants
                or any(
                    not isinstance(v, str)
                    or not 32 <= len(v) <= 512
                    or not re.fullmatch(r"[A-Za-z0-9_.~-]+", v)
                    for v in value.values()
                )
                or len(set(value.values())) != len(value)
            ):
                raise ValueError
            return value
        except (OSError, ValueError, TypeError):
            raise PaperUnavailable("Scoped paper credentials unavailable") from None

    def _call(self, method, tenant, *args):
        if tenant not in self.tenants:
            raise PaperUnavailable("Paper tenant unavailable")
        token = self.credentials()[tenant]
        try:
            with self.client.stream(
                "POST",
                f"{self.url}/v1/paper/{method}",
                json={"tenant": tenant, "args": args},
                headers={"Authorization": "Bearer " + token},
            ) as res:
                res.raise_for_status()
                data = bytearray()
                for chunk in res.iter_bytes():
                    data.extend(chunk)
                    if len(data) > self.MAX_RESPONSE:
                        raise ValueError
            value = json.loads(data)
            if (
                not isinstance(value, dict)
                or set(value) != {"tenant", "mode", "result"}
                or value["tenant"] != tenant
                or value["mode"] != "paper"
            ):
                raise ValueError
            return value["result"]
        except (ValueError, TypeError, httpx.HTTPError):
            raise PaperUnavailable("Independent paper gateway unavailable or invalid") from None

    def ready(self, tenant):
        try:
            return self._call("health", tenant) == {"protocol": "paper-v1", "live_effects": False}
        except PaperUnavailable:
            return False

    def _receipt(self, value, tenant, *, rid=None, command=None, effect=None):
        if value is None:
            return None
        try:
            p = ProviderReceipt(**value)
            p.validate_shape()
            if (
                p.tenant != tenant
                or (rid is not None and p.provider_id != rid)
                or (command is not None and p.command != command)
                or (effect is not None and p.effect != effect)
                or p.provider_id != "fixture:" + fingerprint([tenant, p.command, p.effect])
                or p.artifact != p.result_digest
            ):
                raise ValueError
            return p
        except (ValueError, TypeError):
            raise PaperUnavailable("Independent paper receipt invalid") from None

    def read(self, t, rid):
        return self._receipt(self._call("read", t, rid), t, rid=rid)

    def artifact(self, t, rid):
        return self._call("artifact", t, rid)

    def record(self, t, rid):
        if self.website_source and isinstance(rid, str) and rid.startswith("website:"):
            if t not in self.tenants:
                raise PaperUnavailable("Paper tenant unavailable")
            return self.website_source.record(t, rid)
        if self.public_source:
            if t not in self.tenants:
                raise PaperUnavailable("Paper tenant unavailable")
            return self.public_source.record(t, rid)
        value = self._call("record", t, rid)
        if value is not None and (not isinstance(value, dict) or value.get("id") != rid):
            raise PaperUnavailable("Independent record invalid")
        return value

    def records(self, t):
        if self.public_source:
            raise PaperUnavailable("Public source requires explicit scoped research")
        value = self._call("records", t)
        if (
            not isinstance(value, list)
            or len(value) > 256
            or any(
                not isinstance(r, dict)
                or not all(
                    isinstance(r.get(k), str) and r[k]
                    for k in ("id", "name", "category", "city", "evidence")
                )
                for r in value
            )
            or len({r["id"] for r in value}) != len(value)
        ):
            raise PaperUnavailable("Independent inventory invalid")
        return value

    def opportunity(self, t, oid):
        return self._call("opportunity", t, oid)

    def market_slot(self, t, market, slot):
        return self._call("market_slot", t, market, slot)

    def acceptance(self, t, contract):
        return self._call("acceptance", t, contract)

    def payment(self, t, rid):
        return self._call("payment", t, rid)

    def payment_for_contract(self, t, contract):
        return self._call("payment_for_contract", t, contract)

    def payments_for_contract(self, t, contract):
        return self._call("payments_for_contract", t, contract)

    def financial_closure(self, t, contract):
        return self._call("financial_closure", t, contract)

    def fixture_post(self, t, pid):
        return self._call("fixture_post", t, pid)

    def fixture_removal(self, t, pid):
        return self._call("fixture_removal", t, pid)

    def issue(self, t, p, command, generation, effect, payload, result, cost=0, outcome="SUCCESS"):
        if self.public_source:
            from .contracts import read_only_effect

            if (
                effect != "work"
                or payload.get("source_mode")
                != (
                    self.source_for(payload.get("criteria"))
                    if payload.get("execution") == "ile_read_only"
                    else self.source_mode
                )
                or not read_only_effect(payload)
            ):
                raise PaperUnavailable(
                    "Only scoped read-only paper receipts in public source profile"
                )
        value = self._call(
            "issue", t, p, command, generation, effect, payload, result, cost, outcome
        )
        receipt = self._receipt(value, t, command=command, effect=effect)
        if not receipt or (
            receipt.principal,
            receipt.generation,
            receipt.payload_digest,
            receipt.artifact,
            receipt.cost_cents,
            receipt.outcome,
        ) != (p, generation, fingerprint(payload), fingerprint(result), cost, outcome):
            raise PaperUnavailable("Independent receipt does not bind submitted paper work")
        return receipt

    def submit_fixture_offer(self, t, p, command, generation, payload, draft):
        if self.public_source:
            raise PaperUnavailable("Commercial/publication effects disabled")
        return self._receipt(
            self._call("submit_fixture_offer", t, p, command, generation, payload, draft),
            t,
            command=command,
            effect="work",
        )

    def publish_fixture(self, t, p, command, generation, payload, text):
        if self.public_source:
            raise PaperUnavailable("Commercial/publication effects disabled")
        return self._receipt(
            self._call("publish_fixture", t, p, command, generation, payload, text),
            t,
            command=command,
            effect="work",
        )

    def remove_fixture(self, t, p, command, generation, payload, post):
        if self.public_source:
            raise PaperUnavailable("Commercial/publication effects disabled")
        return self._receipt(
            self._call("remove_fixture", t, p, command, generation, payload, post),
            t,
            command=command,
            effect="compensate",
        )
