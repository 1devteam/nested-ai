"""Trusted deployment anchor for a single local experimental authority store.

The anchor is provisioned once outside the database, not copied from database
policy. It binds a random installation identity to canonical paths, file identity,
trusted keys and executable content. This is not a distributed registry, a secure
hardware identity, or protection against the trusted filesystem administrator.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
from typing import Any
import uuid

from .qualification import canonical, executable_manifest


class InstallationError(ValueError):
    """Invalid, missing or inconsistent trusted installation anchor."""


@dataclass(frozen=True)
class Installation:
    installation_id: str
    store_id: str
    database_path: str
    anchor_path: str
    device: int
    inode: int
    authority: str
    reviewer: str
    genesis_digest: str
    executable_manifest: dict[str, str]

    def document(self) -> dict[str, Any]:
        return {"schema": "ile-local-installation-v1", **vars(self)}


def reserve_anchor(anchor: Path, database: Path) -> int:
    """Reserve the configured external anchor exclusively, never overwrite it."""
    if anchor.resolve() == database.resolve():
        raise InstallationError("anchor must be external to database")
    try:
        return os.open(anchor, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except OSError as exc:
        raise InstallationError("anchor already exists or cannot be reserved") from exc


def create_installation(
    database: Path,
    anchor: Path,
    store_id: str,
    authority: bytes,
    reviewer: bytes,
    genesis_digest: str,
) -> Installation:
    stat = database.stat()
    return Installation(
        uuid.uuid4().hex,
        store_id,
        str(database.resolve(strict=True)),
        str(anchor.resolve(strict=True)),
        stat.st_dev,
        stat.st_ino,
        authority.hex(),
        reviewer.hex(),
        genesis_digest,
        executable_manifest(),
    )


def write_anchor(fd: int, installation: Installation) -> None:
    """Persist the reserved anchor; failed bootstrap remains fail closed."""
    raw = canonical(installation.document())
    view = memoryview(raw)
    while view:
        count = os.write(fd, view)
        if count <= 0:
            raise InstallationError("short anchor write")
        view = view[count:]
    os.fsync(fd)


def load_installation(database: Path, anchor: Path) -> Installation:
    """Validate the external anchor against the exact configured local store."""
    try:
        if anchor.is_symlink() or database.is_symlink():
            raise InstallationError("symbolic installation path")
        with anchor.open("rb") as stream:
            raw = stream.read(100_001)
        if not 0 < len(raw) <= 100_000:
            raise InstallationError("invalid anchor size")
        data = json.loads(raw)
        if not isinstance(data, dict) or data.pop("schema", None) != "ile-local-installation-v1":
            raise InstallationError("invalid anchor schema")
        installation = Installation(**data)
        if canonical(installation.document()) != raw:
            raise InstallationError("noncanonical anchor")
        if (
            not isinstance(installation.installation_id, str)
            or len(installation.installation_id) != 32
            or any(c not in "0123456789abcdef" for c in installation.installation_id)
        ):
            raise InstallationError("invalid installation identity")
        stat = database.stat()
        if (
            installation.database_path != str(database.resolve(strict=True))
            or installation.anchor_path != str(anchor.resolve(strict=True))
            or (installation.device, installation.inode) != (stat.st_dev, stat.st_ino)
        ):
            raise InstallationError("installation path or file identity mismatch")
        return installation
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        raise InstallationError("installation anchor unavailable or invalid") from exc
