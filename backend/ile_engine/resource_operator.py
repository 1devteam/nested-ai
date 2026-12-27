"""Trusted local operator CLI for the native ILE evolution lifecycle.

No web endpoint, automatic review, signing keys in workers, or new authority.
Invoke with the existing Nested database and ILE_RESOURCE_ROOT configured.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
from dataclasses import asdict
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key, load_pem_public_key

from backend.ile_engine.acquisition import propose_from_work
from backend.ile_engine.ile.linguistic.evolution import (
    EvolutionaryOverseer,
    Proposal,
    Rejected,
    bootstrap,
    qualification_message,
)
from backend.ile_engine.ile.linguistic.linguistic_resources import DEFAULT
from backend.ile_engine.ile.linguistic.qualification import canonical, make_evidence
from backend.ile_engine.resources import installation_for, seed_snapshot


def _read(path: Path, maximum: int) -> bytes:
    with path.open("rb") as stream:
        value = stream.read(maximum + 1)
    if len(value) > maximum:
        raise Rejected("operator artifact exceeds size bound")
    return value


def _write(path: Path, value: bytes) -> None:
    with path.open("xb") as stream:
        stream.write(value)


def _document(proposal: Proposal) -> bytes:
    return canonical({**asdict(proposal), "raw": base64.b64encode(proposal.raw).decode("ascii")})


def _proposal(path: Path) -> Proposal:
    data = json.loads(_read(path, 150_000))
    data["raw"] = base64.b64decode(data["raw"], validate=True)
    return Proposal(**data)


def _private(path: Path) -> Ed25519PrivateKey:
    key = load_pem_private_key(_read(path, 4096), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise Rejected("Ed25519 private key required")
    return key


def _public(path: Path) -> Ed25519PublicKey:
    key = load_pem_public_key(_read(path, 4096))
    if not isinstance(key, Ed25519PublicKey):
        raise Rejected("Ed25519 public key required")
    return key


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    initialize = sub.add_parser("init")
    initialize.add_argument("--authority-public", type=Path, required=True)
    initialize.add_argument("--reviewer-public", type=Path, required=True)
    sub.add_parser("status")
    propose = sub.add_parser("propose")
    propose.add_argument("--operation", required=True)
    propose.add_argument("--source-file", type=Path, required=True)
    propose.add_argument("--version", required=True)
    propose.add_argument("--clarification", action="append", default=[])
    propose.add_argument("--collective", action="store_true")
    propose.add_argument("--output", type=Path, required=True)
    rollback = sub.add_parser("rollback-proposal")
    rollback.add_argument("--epoch", type=int, required=True)
    rollback.add_argument("--output", type=Path, required=True)
    qualify = sub.add_parser("qualify")
    qualify.add_argument("--proposal", type=Path, required=True)
    qualify.add_argument("--output", type=Path, required=True)
    review = sub.add_parser("review-sign")
    review.add_argument("--proposal", type=Path, required=True)
    review.add_argument("--evidence", type=Path, required=True)
    review.add_argument("--reviewer-key", type=Path, required=True)
    review.add_argument("--output", type=Path, required=True)
    activate = sub.add_parser("activate")
    activate.add_argument("--proposal", type=Path, required=True)
    activate.add_argument("--evidence", type=Path, required=True)
    activate.add_argument("--signature", type=Path, required=True)
    activate.add_argument("--authority-key", type=Path, required=True)
    args = parser.parse_args()
    target = installation_for(args.tenant)
    if args.command == "init":
        seed_snapshot()  # verify the integrated seed before provisioning
        target.database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        bootstrap(
            target.database,
            target.store_id,
            DEFAULT.read_bytes(),
            _public(args.authority_public),
            _public(args.reviewer_public),
            anchor=target.anchor,
        )
    elif args.command == "propose":
        p = asyncio.run(
            propose_from_work(
                args.tenant,
                args.operation,
                _read(args.source_file, 2000).decode(),
                args.version,
                clarifications=args.clarification,
                collective=args.collective,
            )
        )
        _write(args.output, _document(p))
        return
    elif args.command == "rollback-proposal":
        current, retained = target.current(), target.current(args.epoch)
        p = Proposal(
            current.store_id,
            current.installation_id,
            current.epoch,
            current.digest,
            retained.raw,
            "Restore retained resource",
            args.epoch,
        )
        _write(args.output, _document(p))
        return
    elif args.command in ("qualify", "review-sign", "activate"):
        p = _proposal(args.proposal)
        current = target.current()
        if (p.store_id, p.installation_id, p.base_epoch, p.base_digest) != (
            current.store_id,
            current.installation_id,
            current.epoch,
            current.digest,
        ):
            raise Rejected("proposal no longer belongs to current tenant generation")
        if args.command == "qualify":
            evidence = make_evidence(current.raw, p.raw, rollback=p.rollback_to is not None)
            _write(args.output, evidence)
            if not json.loads(evidence)["qualified"]:
                raise SystemExit("candidate did not qualify; evidence retained")
            return
        evidence = _read(args.evidence, 1_000_000)
        if args.command == "review-sign":
            # Explicit separate reviewer operation, after actual replay and review.
            if evidence != make_evidence(current.raw, p.raw, rollback=p.rollback_to is not None):
                raise Rejected("evidence differs from replay")
            if not json.loads(evidence)["qualified"]:
                raise Rejected("candidate did not qualify")
            _write(
                args.output, _private(args.reviewer_key).sign(qualification_message(p, evidence))
            )
            return
        EvolutionaryOverseer(
            target.database, _private(args.authority_key), anchor=target.anchor
        ).activate(p, evidence, _read(args.signature, 64))
    current = target.current()
    print(
        json.dumps(
            {
                "tenant": args.tenant,
                "epoch": current.epoch,
                "digest": current.digest,
                "version": current.version,
            }
        )
    )


if __name__ == "__main__":
    main()
