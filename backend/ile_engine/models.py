"""Tenant-scoped persistence models for ILE evidence.

These tables store ILE's append-only evidence history. They do not establish
producer authenticity, evidence validity, or learning authorization.
"""

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    JSON,
    String,
    UniqueConstraint,
    func,
)

from backend.database.base import Base


class ILEObservationRecord(Base):
    """One immutable ILE observation, scoped to its Nested tenant."""

    __tablename__ = "ile_observation_records"
    __table_args__ = (
        UniqueConstraint("tenant_id", "identity", name="uq_ile_observation_tenant_identity"),
        Index("ix_ile_observation_tenant_event", "tenant_id", "event"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(
        String(50),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    identity = Column(String(256), nullable=False)
    event = Column(String(256), nullable=False)
    evidence_group = Column(String(256), nullable=False)
    origin = Column(String(256), nullable=False)
    payload = Column(JSON, nullable=False)
    created_at = Column(DateTime, nullable=False, server_default=func.now())


class ILEObservationWithdrawal(Base):
    """Append-only marker withdrawing one tenant's observation."""

    __tablename__ = "ile_observation_withdrawals"
    __table_args__ = (
        UniqueConstraint("tenant_id", "identity", name="uq_ile_withdrawal_tenant_identity"),
        ForeignKeyConstraint(
            ["tenant_id", "identity"],
            ["ile_observation_records.tenant_id", "ile_observation_records.identity"],
            name="fk_ile_withdrawal_observation",
            ondelete="RESTRICT",
        ),
        Index("ix_ile_withdrawal_tenant", "tenant_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    tenant_id = Column(String(50), nullable=False)
    identity = Column(String(256), nullable=False)
    created_at = Column(DateTime, nullable=False, server_default=func.now())


class ILEObservationIndex(Base):
    """Rebuildable structural index, no fact or authority of its own."""

    __tablename__ = "ile_observation_index"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "identity"],
            ["ile_observation_records.tenant_id", "ile_observation_records.identity"],
            name="fk_ile_index_observation",
            ondelete="RESTRICT",
        ),
    )
    tenant_id = Column(String(50), primary_key=True)
    identity = Column(String(256), primary_key=True)
    structure = Column(JSON, nullable=False)
