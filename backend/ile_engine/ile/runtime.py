"""Native ILE runtime entry point for durable observation and induction."""

from __future__ import annotations

from dataclasses import dataclass
from inspect import iscoroutinefunction
from typing import Protocol, cast

from .induction import InductionPolicy, InductionResult, Relation, induce_relations
from .observations import Observation, ObservationLedger
from .storage import SQLiteObservationStore
from .relevance import focused_induction


class AsyncObservationStore(Protocol):
    """Async persistence boundary for host-owned, scope-bound observation stores.

    A host adapter must bind every store instance to one authenticated security
    scope and enforce that scope on every read and write. This interface does
    not authenticate producers, verify evidence, or grant learning authority.
    """

    async def append_frame(self, rows: tuple[Observation, ...]) -> ObservationLedger:
        """Atomically persist a complete observation frame and return its ledger."""
        ...

    async def withdraw(self, identity: str) -> ObservationLedger:
        """Persist an append-only withdrawal marker and return the ledger."""
        ...

    async def snapshot(self) -> ObservationLedger:
        """Load and validate the ledger for this store's bound security scope."""
        ...


class ScopedAsyncObservationStore(AsyncObservationStore, Protocol):
    """The optional host-side scoped persistence capability.

    Legacy host stores only need the unscoped base protocol. Callers requesting
    scoped operations already supply a host that implements this signature.
    """

    async def append_frame(
        self, rows: tuple[Observation, ...], *, scope=None
    ) -> ObservationLedger: ...

    async def withdraw(self, identity: str, *, scope=None) -> ObservationLedger: ...


@dataclass(frozen=True)
class RuntimeResult:
    """The persisted evidence snapshot and its single-owner induction result."""

    ledger: ObservationLedger
    induction: InductionResult
    working_observations: int | None = None
    retained_observations: int | None = None
    decoded_records: int | None = None
    stored_records: int | None = None


class ILELearningRuntime:
    """Connect mechanism observations, durable evidence, and existing induction.

    A mechanism, consumer, or collective operation contributes one or more
    observations to an event frame. This runtime stores them in the common
    evidence graph, then calls the existing induction owner. It does not
    authenticate producer claims or activate a changed language resource.
    """

    def __init__(
        self, store: SQLiteObservationStore, policy: InductionPolicy = InductionPolicy()
    ) -> None:
        if not isinstance(store, SQLiteObservationStore):
            raise TypeError("store must be a SQLiteObservationStore")
        if not isinstance(policy, InductionPolicy):
            raise TypeError("policy must be an InductionPolicy")
        self._store = store
        self._policy = policy

    def observe(self, frame: tuple[Observation, ...]) -> RuntimeResult:
        """Persist a complete event frame and recompute current understanding."""
        ledger = self._store.append_frame(frame)
        return RuntimeResult(ledger, induce_relations(ledger, self._policy))

    def withdraw(self, identity: str) -> RuntimeResult:
        """Persist a correction marker and recompute dependent understanding."""
        ledger = self._store.withdraw(identity)
        return RuntimeResult(ledger, induce_relations(ledger, self._policy))

    def current(self, *, focus: Relation | None = None) -> RuntimeResult:
        """Recompute understanding from the durable observation history."""
        ledger = self._store.snapshot()
        result, working = focused_induction(ledger, focus, self._policy)
        return RuntimeResult(ledger, result, working)


class AsyncILELearningRuntime:
    """Run the existing induction owner against a host-provided async store.

    This lets an async host supply its own durable, tenant-scoped persistence
    without making SQLite or ILE a second host-state owner. The caller remains
    responsible for admitting only evidence that the host has independently
    verified and authorized.
    """

    def __init__(
        self, store: AsyncObservationStore, policy: InductionPolicy = InductionPolicy()
    ) -> None:
        if any(
            not iscoroutinefunction(getattr(store, method, None))
            for method in ("append_frame", "withdraw", "snapshot")
        ):
            raise TypeError("store must implement the async observation store contract")
        if not isinstance(policy, InductionPolicy):
            raise TypeError("policy must be an InductionPolicy")
        self._store = store
        self._policy = policy

    async def observe(self, frame: tuple[Observation, ...], *, scope=None) -> RuntimeResult:
        """Persist a frame through the host store and recompute understanding."""
        ledger = (
            await cast(ScopedAsyncObservationStore, self._store).append_frame(frame, scope=scope)
            if scope is not None
            else await self._store.append_frame(frame)
        )
        return RuntimeResult(
            ledger,
            (
                InductionResult((), (), True)
                if scope is not None
                else induce_relations(ledger, self._policy)
            ),
        )

    async def withdraw(self, identity: str, *, scope=None) -> RuntimeResult:
        """Persist a correction through the host store and recompute dependencies."""
        ledger = (
            await cast(ScopedAsyncObservationStore, self._store).withdraw(identity, scope=scope)
            if scope is not None
            else await self._store.withdraw(identity)
        )
        return RuntimeResult(
            ledger,
            (
                InductionResult((), (), True)
                if scope is not None
                else induce_relations(ledger, self._policy)
            ),
        )

    async def read(self, scope):
        """Explicit historic evidence lookup, not a qualified conclusion."""
        p = await self._store.select_evidence(scopes=(scope,))
        return RuntimeResult(
            p.ledger, InductionResult((), (), True), p.working, p.retained, p.decoded, p.stored
        )

    async def proof_snapshot(self, focuses):
        return await self._store.select_evidence(focuses=tuple(focuses), policy=self._policy)

    async def current(self, *, focus: Relation | None = None) -> RuntimeResult:
        """Recompute understanding from the host store's scoped durable history."""
        if focus is not None and hasattr(self._store, "select_evidence"):
            from backend.ile_engine.memory_index import selected_induction

            p = await self.proof_snapshot((focus,))
            return RuntimeResult(
                p.ledger,
                selected_induction(p, focus, self._policy),
                p.working,
                p.retained,
                p.decoded,
                p.stored,
            )
        ledger = await self._store.snapshot()
        result, working = focused_induction(ledger, focus, self._policy)
        return RuntimeResult(ledger, result, working, len(ledger.observations))
