"""Bounded typed-information composition subject; no host or execution authority."""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Mapping

from .relation_scope import Key, valid_scoped_key


@dataclass
class Relations:
    """Explicit same-tenant reference edges, resolved at read time."""

    edges: dict[Key, Key] = field(default_factory=dict)

    def resolve(
        self, key: Key, facts: Mapping[Key, str], *, tenant: str | None = None
    ) -> tuple[dict[str, Any], list[Key]]:
        """Collect scoped assertions along a bounded chain; fail closed on invalid scope."""
        seen: list[Key] = []
        values: list[str] = []
        while True:
            if not valid_scoped_key(tenant, key):
                return {"status": "invalid_scope"}, []
            if key in seen:
                return {"status": "cycle", **({"values": values} if values else {})}, seen
            if key in facts and facts[key] not in values:
                values.append(facts[key])
            if key not in self.edges:
                if len(values) > 1:
                    return {"status": "conflict", "values": values}, seen
                if key not in facts:
                    return (
                        {"status": "unresolved", "values": values}
                        if values
                        else {"status": "unknown"}
                    ), seen
                return {"status": "known", "value": values[0]}, seen
            target = self.edges[key]
            if not valid_scoped_key(tenant, target):
                return {"status": "invalid_scope"}, []
            if len(seen) >= 32:
                return {"status": "depth_limit", **({"values": values} if values else {})}, seen
            seen.append(key)
            key = target
