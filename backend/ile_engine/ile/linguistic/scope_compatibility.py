"""The pinned ILE scoped compatibility resolver delegates to Relations."""

from typing import Mapping
from .composition_v2_relations import Key, Relations


def scoped_resolve(
    tenant: str, key: Key, facts: Mapping[Key, str], edges: Mapping[Key, Key]
) -> tuple[dict, list[Key]]:
    """Compatibility entry point; the relation owner enforces scope itself."""
    return Relations(dict(edges)).resolve(key, facts, tenant=tenant)
