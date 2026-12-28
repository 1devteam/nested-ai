"""Derived, immutable metadata for selecting evidence from the canonical archive.

The index cannot supply an observation or qualify a conclusion. A readback
verifies the selected original row's digest and reconstructs its virtual views.
"""

from dataclasses import dataclass
from hashlib import sha256
import json

from .ile.frames import expand, MARKER, decode, role_values, role_views
from .ile.observations import Observation, ObservationLedger
from .ile.relevance import Index
from .ile.induction import InductionResult, InductionPolicy, induce_relations

MAX_ARCHIVE_ROWS = 100_000
MAX_ARCHIVE_BYTES = 256_000_000
MAX_CATALOG_VIEWS = 500_000
MAX_CATALOG_BYTES = 128_000_000
MAX_WORKING_ROWS = 4096
MAX_WORKING_BYTES = 2_000_000


class MemoryPressure(ValueError):
    """A complete selected evidence set exceeds a declared working bound."""


def decode_observation(payload):
    row = dict(payload)
    for key in ("context", "dependencies", "contradictions"):
        if type(row[key]) is not list:
            raise ValueError("invalid stored observation sequence")
        row[key] = tuple(row[key])
    o = Observation(**row)
    if json.loads(o.encode()) != payload:
        raise ValueError("invalid stored observation representation")
    if len(o.encode()) > 16384:
        raise ValueError("observation size bound exceeded")
    return o


def role_key(role, value):
    """Exact role/value key for locating original source facts by content."""
    return sha256(
        json.dumps([role, value], ensure_ascii=True, separators=(",", ":")).encode()
    ).hexdigest()


def structure(observation):
    # The source-frame role names identify deterministic views. Do not
    # store a duplicate metadata row for every virtual directional view.
    base = observation.as_dict()
    del base["outcome"]
    values = role_values(decode(observation)) if observation.relationship == MARKER else {}
    raw = observation.encode()
    return {
        "version": 1,
        "digest": sha256(raw).hexdigest(),
        "bytes": len(raw),
        "observation": base,
        "roles": sorted(values),
        "role_keys": sorted(role_key(role, value) for role, value in values.items()),
    }


@dataclass(frozen=True)
class Scope:
    identities: tuple = ()
    events: tuple = ()
    subjects: tuple = ()
    origins: tuple = ()
    context: tuple = ()
    groups: tuple = ()
    role_pairs: tuple = ()

    def matches(self, o):
        return (
            o.identity in self.identities
            or o.event in self.events
            or o.subject in self.subjects
            or o.origin in self.origins
            or bool(set(o.context).intersection(self.context))
            or o.evidence_group in self.groups
        )


@dataclass(frozen=True)
class Projection:
    ledger: ObservationLedger
    retained: int
    stored: int
    decoded: int
    archive_bytes: int
    working: int
    incomplete: bool = False


class Catalog:
    def __init__(self, records, withdrawn):
        self.records = {}
        self.rows = []
        self.owner = {}
        self.by_identity = {}
        self.withdrawn = tuple(withdrawn)
        self.raw_bytes = 0
        self.index_bytes = 0
        for identity, meta in records:
            if (
                not isinstance(meta, dict)
                or set(meta) != {"version", "digest", "bytes", "observation", "roles", "role_keys"}
                or meta["version"] != 1
            ):
                raise ValueError("missing or invalid evidence index")
            if (
                identity in self.records
                or not isinstance(meta["bytes"], int)
                or not 0 < meta["bytes"] <= 16384
                or not isinstance(meta["observation"], dict)
                or meta["observation"].get("identity") != identity
                or not isinstance(meta["roles"], list)
                or not isinstance(meta["role_keys"], list)
                or len(meta["role_keys"]) != len(meta["roles"])
                or len(set(meta["roles"])) != len(meta["roles"])
                or meta["roles"] != sorted(meta["roles"])
            ):
                raise ValueError("invalid evidence index anchor")
            self.records[identity] = meta
            self.raw_bytes += meta["bytes"]
            self.index_bytes += len(
                json.dumps(meta, sort_keys=True, separators=(",", ":")).encode()
            )
            m = dict(meta["observation"])
            m["outcome"] = "success" if m["kind"] == "utilization" else "index_only"
            for k in ("context", "dependencies", "contradictions"):
                m[k] = tuple(m[k])
            anchor = Observation(**m)
            if bool(meta["roles"]) != (anchor.relationship == MARKER):
                raise ValueError("invalid evidence index role shape")
            views = (anchor,) + role_views(anchor, meta["roles"]) if meta["roles"] else (anchor,)
            for o in views:
                if (
                    o.identity in self.owner
                    or not set(o.dependencies + o.contradictions) <= self.owner.keys()
                ):
                    raise ValueError("invalid evidence index dependency")
                self.owner[o.identity] = identity
                self.by_identity[o.identity] = o
                self.rows.append(o)
            if (
                len(self.rows) > MAX_CATALOG_VIEWS
                or len(self.records) > MAX_ARCHIVE_ROWS
                or self.raw_bytes > MAX_ARCHIVE_BYTES
                or self.index_bytes > MAX_CATALOG_BYTES
            ):
                raise MemoryPressure("archive capacity exceeded")
        if (
            len(set(self.withdrawn)) != len(self.withdrawn)
            or not set(self.withdrawn) <= self.records.keys()
        ):
            raise ValueError("invalid archived withdrawals")

    def choose(self, scopes=(), focuses=(), *, policy=InductionPolicy(), all_rows=False):
        if all_rows:
            return set(self.owner)
        chosen = {r.identity for r in self.rows if any(s.matches(r) for s in scopes)}
        for scope in scopes:
            if scope.role_pairs:
                keys = {role_key(role, value) for role, value in scope.role_pairs}
                chosen.update(
                    identity for identity, m in self.records.items() if keys <= set(m["role_keys"])
                )
        if focuses:
            if policy != InductionPolicy():
                raise MemoryPressure("unsupported indexed induction policy")
            # Exact same candidate-discovery algorithm; the index stubs do
            # not enter authoritative induction. No raw outcome is consumed.
            index, _ = Index.build(self.rows, self.withdrawn)
            for focus in focuses:
                ids, _ = index.select(focus.subject, focus.object)
                chosen.update(ids)
            return index.closure(chosen)
        # Also close references for non-inferential historic lookups.
        queued = list(chosen)
        while queued:
            r = self.by_identity[queued.pop()]
            for d in r.dependencies + r.contradictions:
                if d not in chosen:
                    chosen.add(d)
                    queued.append(d)
        return chosen

    def hydration_keys(self, ids):
        return tuple(dict.fromkeys(self.owner[r.identity] for r in self.rows if r.identity in ids))

    def hydrate(self, ids, payloads, *, audit=False):
        keys = self.hydration_keys(ids)
        if set(keys) != set(payloads):
            raise ValueError("archive selection missing evidence")
        rows = []
        for key in keys:
            original = decode_observation(payloads[key])
            if original.identity != key or structure(original) != self.records[key]:
                raise ValueError("archive index differs from original evidence")
            rows.extend(o for o in expand((original,)) if o.identity in ids)
        ledger = ObservationLedger(tuple(rows), tuple(w for w in self.withdrawn if w in ids))
        # Full snapshot is an explicit diagnostic/historical export. It is not
        # an admissible working proof merely because it can be exported.
        if not audit:
            if len(rows) > MAX_WORKING_ROWS or len(ledger.encode()) > MAX_WORKING_BYTES:
                raise MemoryPressure("selected evidence exceeds working capacity")
            ledger = ObservationLedger.replay(ledger.encode())
        return Projection(
            ledger, len(self.rows), len(self.records), len(keys), self.raw_bytes, len(rows)
        )

    def empty_hold(self):
        return Projection(
            ObservationLedger(), len(self.rows), len(self.records), 0, self.raw_bytes, 0, True
        )


def selected_induction(projection, focus, policy=InductionPolicy()):
    if projection.incomplete:
        return InductionResult((), (), True)
    return induce_relations(projection.ledger, policy, focus=focus)
