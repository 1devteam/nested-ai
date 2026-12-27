"""SCALE-01 candidate typed boundaries. Synthetic money and provider effects only."""

from dataclasses import dataclass
from typing import Literal
from .identity import fingerprint


@dataclass(frozen=True)
class ProviderReceipt:
    tenant: str
    principal: str
    command: str
    effect: str
    generation: int
    payload_digest: str
    outcome: Literal["SUCCESS", "NO_EFFECT"]
    artifact: str
    cost_cents: int
    provider_id: str
    result_digest: str

    def validate_shape(self) -> None:
        if (
            not all(
                isinstance(x, str) and x
                for x in (
                    self.tenant,
                    self.principal,
                    self.command,
                    self.effect,
                    self.payload_digest,
                    self.artifact,
                    self.provider_id,
                    self.result_digest,
                )
            )
            or type(self.generation) is not int
            or self.generation < 1
            or self.outcome not in ("SUCCESS", "NO_EFFECT")
            or type(self.cost_cents) is not int
            or self.cost_cents < 0
            or (self.outcome == "NO_EFFECT" and self.cost_cents != 0)
        ):
            raise ValueError("invalid provider receipt")

    @property
    def digest(self):
        return fingerprint(vars(self))


def read_only_effect(payload):
    """Exactly the existing fixture read or the explicitly sealed public source.
    This is an effect classification, never permission or factual validation.
    """
    if payload.get("effect_kind") == "fixture_read_only":
        return not payload.get("source_mode")
    return (
        payload.get("effect_kind") == "public_source_read"
        and payload.get("source_mode") in ("austin_issued_permits", "public_website")
        and payload.get("execution") in ("ile_read_only", "native_contract")
        and not any(
            x in payload for x in ("operation", "campaign_contract", "specialized_contract")
        )
    )
