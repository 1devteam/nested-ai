"""Bounded typed-information composition subject; no host or execution authority."""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Mapping

from .relation_scope import Key, valid_scoped_key


@dataclass
class Relations:
    """Explicit same-tenant reference edges, resolved at read time."""

    edges: dict[Key, Key] = field(default_factory=dict)

    def resolve(
        self, key: Key, facts: Mapping[Key, str], *, tenant: str | None = None
    ) -> tuple[str, list[Key]]:
        """Resolve within explicit scope; retain the legacy scalar unknown contract."""
        seen: list[Key] = []
        while True:
            if not valid_scoped_key(tenant, key):
                return "unknown", []
            if key in facts:
                return facts[key], seen
            if key not in self.edges:
                return "unknown", seen
            target = self.edges[key]
            if not valid_scoped_key(tenant, target):
                return "unknown", []
            if key in seen or len(seen) >= 32:
                return "unknown", seen
            seen.append(key)
            key = target
