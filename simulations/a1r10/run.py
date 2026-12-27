"""Native configured document scope and independent public read witness.

Optional R10_WITNESS_PROXY deliberately substitutes the transport only in the
disposable API subprocess when cloud direct DNS is unavailable. It is not an
application fallback, and exact direct pinned TLS is covered in unit controls.
"""

import json
import os
import sys
import ssl
from pathlib import Path
from subprocess import PIPE
from asyncio import create_subprocess_exec
from unittest.mock import patch
from datetime import datetime, timezone

import httpx

from simulations.a1r8.run import World as R8World
from simulations.scale04 import run as base
from simulations.scale02.run import T, U, V, M
from backend.database.session import SessionLocal
from backend.database.models import Tenant
from backend.core.execution.identity import fingerprint

URL = "https://www.iana.org/domains/reserved"
GOAL = f"Review the public document at {URL} and report its contents. Do not contact anyone."


class World(R8World):
    def __init__(self, path, services, reopen=False):
        super().__init__(path, services, reopen)
        self.documents = False
        with SessionLocal() as db:
            org = db.get(Tenant, T)
            cfg = dict(org.settings["fixture_governance"])
            cfg["paper_public_website_read"] = True
            org.settings = {**org.settings, "fixture_governance": cfg}
            db.commit()

    async def start_api(self):
        self.api_env["PAPER_PUBLIC_WEBSITE_READ"] = "true"
        self.api_env["PAPER_PUBLIC_DOCUMENT_READ"] = "true" if self.documents else "false"
        proxy = os.environ.get("R10_WITNESS_PROXY")
        if proxy:
            # This test-only launcher still uses the ordinary ASGI entrypoint.
            self.api_env["R10_WITNESS_PROXY"] = proxy
            os.environ["TGSE_R4_SHADOW_ENTRY"] = str(
                Path(__file__).with_name("witness_transport.py").resolve()
            )
        await super().start_api()

    async def document(self):
        await self.boot()
        initial = self.cash()
        before = self.count()
        status, _ = await self.query(GOAL, "not-delegated")
        self.check("old homepage grant cannot open document authority", status, 422)
        self.check("old grant makes no command", self.count(), before)
        self.check("old grant makes no expense", self.cash(), initial)
        h = await self.req("GET", "/health", user=None)
        self.check(
            "old grant zero discovery", h["public_website_last_read"]["discovery_requests"], 0
        )
        await self.stop_api()
        # Explicit operator grant using the real provisioning owner.
        env = self.api_env | {"PAPER_PUBLIC_DOCUMENT_READ": "true"}
        args = [
            sys.executable,
            "-m",
            "scripts.provision_paper",
            "--tenant",
            T,
            "--principal",
            U,
            "--agent",
            "agent-" + T,
            "--confirm-paper-only",
            "--research-source",
            "austin_issued_permits",
            "--confirm-public-read-only",
            "--delegate-public-document-read",
        ]
        proc = await create_subprocess_exec(*args, env=env, stdout=PIPE, stderr=PIPE)
        out, err = await proc.communicate()
        (self.path / "grant.log").write_bytes(out + err)
        self.check("operator grant exit", proc.returncode, 0)
        self.check("operator grant did not alter treasury", self.cash(), initial)
        self.documents = True
        await self.start_api()
        h = await self.req("GET", "/health", user=None)
        self.check(
            "document class explicitly enabled",
            h["public_website_last_read"]["documents_enabled"],
            True,
        )
        status, command = await self.query(GOAL, "actual-document")
        self.check("new public document admitted", status, 201)
        view = await self.terminal(command["id"])
        self.check("actual document mission completed", view["status"], "completed")
        artifact = view["result"]["artifacts"][0]
        self.check("actual source class", artifact["category"], "public document")
        self.check("exact locator", artifact["website"], URL)
        self.check("model not used", view["result"]["model_used"], False)
        self.check("no contact", artifact["no_contact"], True)
        self.check("no real income claim", artifact["real_income_verified"], False)
        self.check(
            "receipt-bound assertion",
            artifact["source_assertions_digest"],
            fingerprint(artifact["source_assertions"]),
        )
        # Independent source request, no application adapter or projection function.
        async with httpx.AsyncClient(
            proxy=os.environ.get("R10_WITNESS_PROXY"),
            trust_env=False,
            timeout=20,
            verify=ssl.create_default_context(),
            follow_redirects=False,
        ) as client:
            response = await client.get(URL)
        self.check("independent HTTP success", response.status_code, 200)
        text = " ".join(x["text"] for g in artifact["source_assertions"][0]["sections"] for x in g)
        self.check(
            "IANA reserved-domain terminology present in independent page and result",
            "example.com" in text.casefold() and "example.com" in response.text.casefold(),
            True,
        )
        from bs4 import BeautifulSoup

        independent_text = " ".join(
            BeautifulSoup(response.content, "html.parser").get_text(" ", strip=True).split()
        )
        for item in (x for group in artifact["source_assertions"][0]["sections"] for x in group):
            self.check(
                "independent published document passage", item["text"] in independent_text, True
            )
        self.record_result("document-artifact", artifact)
        self.check("exact one paper charge", self.cash(), initial - 25)
        h = await self.req("GET", "/health", user=None)
        self.check("one discovery observed", h["public_website_last_read"]["discovery_requests"], 1)
        self.check(
            "separate read-back observed",
            h["public_website_last_read"]["readback_requests"] >= 1,
            True,
        )
        await self.learned(view["id"])
        self.check(
            "receipt-bound document capability learned",
            await self.rt.observer.supports(T, "researcher", "public document"),
            True,
        )
        await self.stop_api()
        await self.start_api()
        status, replay = await self.query(GOAL, "actual-document")
        self.check("same command after restart", replay["id"], command["id"])
        self.check("same original receipt artifact", await self.terminal(command["id"]), view)
        self.check("no duplicate paper charge", self.cash(), initial - 25)
        self.check(
            "no fresh read on exact replay",
            (await self.req("GET", "/health", user=None))["public_website_last_read"][
                "discovery_requests"
            ],
            0,
        )
        holdout = "https://www.python.org/about/"
        second_goal = f"Inspect the public page at {holdout} and summarize its contents."
        status, second = await self.query(second_goal, "independent-heldout-domain")
        self.check("unfamiliar second domain admitted without additional delegation", status, 201)
        other = await self.terminal(second["id"])
        self.check("unfamiliar domain completed", other["status"], "completed")
        second_artifact = other["result"]["artifacts"][0]
        self.check("second domain exact locator", second_artifact["website"], holdout)
        self.check("different source identity", second_artifact["ids"] != artifact["ids"], True)
        self.check(
            "same mechanism found semantic main region",
            second_artifact["source_assertions"][0]["selection"],
            "main/article",
        )
        self.check("second domain no model", other["result"]["model_used"], False)
        async with httpx.AsyncClient(
            proxy=os.environ.get("R10_WITNESS_PROXY"),
            trust_env=False,
            timeout=20,
            verify=ssl.create_default_context(),
            follow_redirects=False,
        ) as client:
            second_response = await client.get(holdout)
        self.check("second independent HTTP success", second_response.status_code, 200)
        second_text = " ".join(
            BeautifulSoup(second_response.content, "html.parser").get_text(" ", strip=True).split()
        )
        for entry in (
            x for group in second_artifact["source_assertions"][0]["sections"] for x in group
        ):
            self.check("second independently observed passage", entry["text"] in second_text, True)
        self.record_result("heldout-document-artifact", second_artifact)
        self.check("two verified paper charges", self.cash(), initial - 50)
        self.check(
            "second domain fresh discovery",
            (await self.req("GET", "/health", user=None))["public_website_last_read"][
                "discovery_requests"
            ],
            1,
        )
        await self.learned(other["id"])
        for label, goal in (
            ("private", "Read https://127.0.0.1/ and summarize it."),
            ("message", GOAL + " Send an email."),
            ("ambiguous", "Read https://www.iana.org/domains/../reserved and summarize it."),
        ):
            status, _ = await self.query(goal, label)
            self.check(label + " held", status, 422)
        with SessionLocal() as db:
            org = db.get(Tenant, T)
            cfg = dict(org.settings["fixture_governance"])
            cfg["paper_public_document_read"] = False
            org.settings = {**org.settings, "fixture_governance": cfg}
            db.commit()
        status, _ = await self.query(GOAL, "revoked")
        self.check("live revoked class held", status, 403)
        self.check("no extra charge after revoke", self.cash(), initial - 50)
        self.check(
            "no extra discovery after denied/revoked requests",
            (await self.req("GET", "/health", user=None))["public_website_last_read"][
                "discovery_requests"
            ],
            1,
        )
        await self.no_model()


async def extras(w, i):
    if i != 272:
        raise ValueError(i)
    try:
        await w.document()
    finally:
        await w.halt()


def main():
    with patch.object(base, "PostgresWorld", World), patch.object(base, "extras", extras):
        return base.main()


if __name__ == "__main__":
    raise SystemExit(main())
