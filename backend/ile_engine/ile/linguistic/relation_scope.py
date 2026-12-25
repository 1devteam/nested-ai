"""Shared key contract; caller scope is trusted context, not authentication."""

from __future__ import annotations

Key = tuple[str, str, str]


def valid_scoped_key(tenant: object, key: object) -> bool:
    """Accept only nonblank, three-component keys within the explicit scope."""
    return (
        isinstance(tenant, str)
        and bool(tenant.strip())
        and isinstance(key, tuple)
        and len(key) == 3
        and all(isinstance(part, str) and bool(part.strip()) for part in key)
        and key[0] == tenant
    )
