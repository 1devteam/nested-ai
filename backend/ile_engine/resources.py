"""Tenant-scoped bridge to ILE's existing resource evolution owner.

Normal workers can read pinned generations; they never hold signing credentials.
Explicit provisioning and activation are operator operations of the existing ILE
EvolutionaryOverseer, not Nested mission authorization. No runtime is duplicated.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from backend.config.settings import settings
from backend.ile_engine.ile.linguistic.evolution import Generation, read_generation, Rejected
from backend.ile_engine.ile.linguistic.linguistic_resources import ResourceSnapshot, DEFAULT
from backend.ile_engine.ile.linguistic.installation import load_installation
from backend.ile_engine.ile.linguistic.qualification import executable_manifest

SEED_DIGEST = "c71c319732f320c6e649637bf63d95e01948fe26d0f9853b2a1341ef1034b7ec"


@dataclass(frozen=True)
class ResourceInstallation:
    store_id: str
    database: Path
    anchor: Path

    def current(self, epoch: int | None = None) -> Generation:
        installation = load_installation(self.database, self.anchor)
        if installation.store_id != self.store_id:
            raise Rejected("tenant resource identity mismatch")
        if installation.executable_manifest != executable_manifest():
            raise Rejected("resource installation executable differs")
        generation = read_generation(self.database, epoch, anchor=self.anchor)
        if generation.store_id != self.store_id:
            raise Rejected("tenant resource identity mismatch")
        return generation


def installation_for(tenant_id: str, root: str | Path | None = None) -> ResourceInstallation:
    if not isinstance(tenant_id, str) or not tenant_id or len(tenant_id) > 50:
        raise ValueError("invalid tenant identifier")
    configured = root if root is not None else settings.ILE_RESOURCE_ROOT
    if not configured:
        raise ValueError("ILE resource root is not configured")
    directory = Path(configured)
    if not directory.is_absolute() or directory.is_symlink():
        raise ValueError("absolute trusted ILE resource root required")
    tenant_directory = directory / sha256(tenant_id.encode()).hexdigest()
    if tenant_directory.is_symlink():
        raise ValueError("symbolic tenant installation directory")
    return ResourceInstallation(
        "nested:" + tenant_id,
        tenant_directory / "resource.sqlite",
        tenant_directory / "anchor.json",
    )


@lru_cache(maxsize=1)
def seed_snapshot() -> ResourceSnapshot:
    snapshot = ResourceSnapshot.load(DEFAULT)
    if snapshot.digest != SEED_DIGEST:
        raise ValueError("ILE resource differs from the integrated seed")
    return snapshot


def generation_binding(generation: Generation) -> str:
    return f"ile-generation:{generation.installation_id}:{generation.epoch}"


def snapshot_for(tenant_id: str) -> tuple[ResourceSnapshot, str | None]:
    """Pin exactly one generation per interaction; never reuse a stale cached head."""
    if not settings.ILE_RESOURCE_ROOT:
        return seed_snapshot(), None
    generation = installation_for(tenant_id).current()
    return generation.snapshot(), generation_binding(generation)
