"""Campaign application contract over existing canonical Admission, Lifecycle, Saga.

The retained report is private, and only a generic redacted aggregate draft can
be explicitly approved for fixture-only posting. No credential or live tool path.
"""

from datetime import datetime, timezone
from fastapi import HTTPException
from .identity import identity, fingerprint
from .profile import conflict
from .campaign_contract import (
    BRIEF,
    DRAFT,
    PUBLISH,
    REMOVE,
    expected_draft,
    draft_for_publish,
    publication_readback,
)
from .artifacts import reviewed_report, proof_binding
from .saga import Saga


class CampaignApplication:
    def __init__(self, app):
        self.app = app
        self.repo = app.repo
        self.reader = app.provider

    def get(self, user, campaign):
        key, row = self.app.get(user, campaign)
        if row["intent"].get("metadata", {}).get("entry") != "campaign":
            raise HTTPException(404, "Campaign not found")
        return key, row

    async def create(self, user, token, req):
        t, p = self.app.scope(user)
        if (
            req.content_mode != "aggregate_summary"
            or not req.report_run_id
            or req.brief != BRIEF
            or req.total_posts != 1
            or req.auto_schedule
            or not self.app.agent_lookup(t, req.agent_id)
        ):
            raise HTTPException(
                422,
                "Campaign requires bounded aggregate-only report draft; no automatic publication",
            )
        parent, row = self.app.get(user, req.report_run_id)
        review = reviewed_report(self.repo.tenant_snapshot(t), parent, self.reader, t, p)
        if not review:
            conflict("Accepted reviewed report required")
        payload = {
            "campaign_contract": DRAFT,
            "report_parent": parent,
            "report_binding": review[0],
            "platform": req.platform,
            "brief": req.brief,
            "agent_id": req.agent_id,
            "effect_kind": "fixture_read_only",
        }
        spec = {
            "entry": "campaign",
            "name": req.name,
            "platform": req.platform,
            "brief": req.brief,
            "agent_id": req.agent_id,
            "report_run_id": req.report_run_id,
            "total_posts": 1,
        }
        intent = {
            "paid": False,
            "deadline": 100000,
            "metadata": spec,
            "paper_quote": {"book": "paper:USD", "max_cost_cents": 100},
            "effects": {"work": payload},
        }
        b = identity("campaign-create", token)
        key = self.app.admit.submit(t, p, b, intent, self.app.grant(t, p, intent, binding=b))
        if key is None:
            conflict("Campaign draft admission rejected")
        return self.view(user, self.app.public(key))

    def publication_key(self, db, t, p, key):
        return db["keys"].get(identity(t, p, identity("campaign-publish", key)))

    def view(self, user, campaign):
        key, row = self.get(user, campaign)
        t, p = self.app.scope(user)
        db = self.repo.tenant_snapshot(t)
        meta = row["intent"]["metadata"]
        d = proof_binding(db, key, self.reader, t, p)
        publication_key = self.publication_key(db, t, p, key)
        pr = db["commands"].get(publication_key)
        publication = None
        removed = False
        phase = "draft_" + row["state"]
        if d:
            phase = "awaiting_fixture_approval"
        if pr:
            phase = "fixture_" + pr["state"]
            q = proof_binding(db, publication_key, self.reader, t, p)
            if q:
                publication = q[1]
                phase = "fixture_published"
            undo_key = db["keys"].get(
                identity(t, p, identity("saga-compensation", publication_key, "work"))
            )
            undo = db["commands"].get(undo_key)
            if undo and undo["state"] == "succeeded":
                # Tombstone is verified by compensation acceptance.
                record = db["effects"].get(identity(undo_key, "compensate"))
                if record and record["outcome"] == "SUCCESS":
                    old = publication_readback(
                        db, pr["intent"]["effects"]["work"], self.reader, t, p
                    )
                    if old and self.reader.fixture_removal(t, old["post_id"]):
                        removed = True
                        publication = old
                        phase = "fixture_removed"
        return {
            **{k: meta[k] for k in ("name", "platform", "brief", "agent_id", "total_posts")},
            "id": campaign,
            "tenant_id": t,
            "posts_published": 0,
            "fixture_posts_published": int(publication is not None and not removed),
            "status": phase,
            "created_at": datetime.fromtimestamp(0, timezone.utc).isoformat(),
            "last_post_at": None,
            "draft": {"binding": d[0], "artifact": d[1]} if d else None,
            "fixture_publication": publication,
            "fixture_removed": removed,
            "publication_command": self.app.public(publication_key) if publication_key else None,
        }

    def list(self, user):
        t, p = self.app.scope(user)
        return [
            self.view(user, self.app.public(k))
            for k, r in self.repo.tenant_snapshot(t)["commands"].items()
            if r["principal"] == p and r["intent"].get("metadata", {}).get("entry") == "campaign"
        ]

    async def publish(self, user, campaign, approved_digest, fixture_only):
        if fixture_only is not True or not approved_digest:
            raise HTTPException(422, "Explicit fixture-only draft approval required")
        key, row = self.get(user, campaign)
        t, p = self.app.scope(user)
        db = self.repo.tenant_snapshot(t)
        d = proof_binding(db, key, self.reader, t, p)
        if not d or d[0]["artifact_digest"] != approved_digest:
            conflict("Approval must bind accepted exact draft")
        meta = row["intent"]["metadata"]
        if not self.app.agent_lookup(t, meta["agent_id"]):
            conflict("Campaign agent unavailable")
        payload = {
            "campaign_contract": PUBLISH,
            "campaign": key,
            "draft_binding": d[0],
            "content_digest": d[1]["content_digest"],
            "platform": meta["platform"],
            "agent_id": meta["agent_id"],
            "fixture_only": True,
        }
        intent = {
            "paid": False,
            "deadline": 100000,
            "metadata": {"entry": "campaign_publish", "campaign": campaign},
            "effects": {"work": payload},
            "compensations": {"work": REMOVE},
            "paper_quote": {"book": "paper:USD", "max_cost_cents": 100},
        }
        b = identity("campaign-publish", key)
        k = self.app.admit.submit(t, p, b, intent, self.app.grant(t, p, intent, binding=b))
        if k is None:
            conflict("Fixture publication admission rejected")
        view = self.view(user, campaign)
        return {
            "campaign_id": campaign,
            "post_index": 0,
            "success": view["status"] == "fixture_published",
            "simulated": True,
            "post_id": (
                view["fixture_publication"]["post_id"] if view["fixture_publication"] else None
            ),
            "message": view["status"],
            "publication_command": self.app.public(k),
        }

    def cancel(self, user, campaign):
        key, row = self.get(user, campaign)
        t, p = self.app.scope(user)
        db = self.repo.tenant_snapshot(t)
        k = self.publication_key(db, t, p, key) or key
        if not self.app.life.cancel(k, t, p, identity("campaign-cancel", k)):
            conflict("No cancellable campaign effect")
        return self.view(user, campaign)

    def compensate(self, user, campaign, fixture_only):
        if fixture_only is not True:
            raise HTTPException(422, "Explicit fixture-only removal required")
        key, row = self.get(user, campaign)
        t, p = self.app.scope(user)
        db = self.repo.tenant_snapshot(t)
        k = self.publication_key(db, t, p, key)
        if not k:
            conflict("No fixture publication")
        saga = Saga(self.repo)
        proposal = saga.proposal(k, "work", t, p, 100000)
        if not proposal:
            conflict("No definitive stopped effect to compensate")
        child = saga.dispatch(
            k,
            "work",
            t,
            p,
            100000,
            self.app.grant(t, p, proposal, binding=identity("saga-compensation", k, "work")),
        )
        if child is None:
            conflict("Compensation admission rejected")
        return {
            "campaign_id": campaign,
            "compensation_command": self.app.public(child),
            "simulated": True,
        }
