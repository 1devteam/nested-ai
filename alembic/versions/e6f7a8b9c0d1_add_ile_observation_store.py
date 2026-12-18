"""add_tenant_scoped_ile_observation_store

Revision ID: e6f7a8b9c0d1
Revises: d4e5f6a7b8c9
Create Date: 2026-12-18

Adds tenant-scoped append-only persistence for the vendored ILE evidence ledger.
This migration stores observations; it does not authorize evidence admission.
"""
from alembic import op
import sqlalchemy as sa

revision = "e6f7a8b9c0d1"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ile_observation_records",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "tenant_id",
            sa.String(length=50),
            sa.ForeignKey("tenants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("identity", sa.String(length=256), nullable=False),
        sa.Column("event", sa.String(length=256), nullable=False),
        sa.Column("evidence_group", sa.String(length=256), nullable=False),
        sa.Column("origin", sa.String(length=256), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "tenant_id", "identity", name="uq_ile_observation_tenant_identity"
        ),
    )
    op.create_index(
        "ix_ile_observation_tenant_event",
        "ile_observation_records",
        ["tenant_id", "event"],
    )
    op.create_table(
        "ile_observation_withdrawals",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(length=50), nullable=False),
        sa.Column("identity", sa.String(length=256), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "tenant_id", "identity", name="uq_ile_withdrawal_tenant_identity"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "identity"],
            ["ile_observation_records.tenant_id", "ile_observation_records.identity"],
            name="fk_ile_withdrawal_observation",
            ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "ix_ile_withdrawal_tenant",
        "ile_observation_withdrawals",
        ["tenant_id"],
    )

    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute(
            sa.text(
                "CREATE TRIGGER trg_ile_observation_records_reject_update "
                "BEFORE UPDATE ON ile_observation_records BEGIN "
                "SELECT RAISE(ABORT, 'ILE evidence history is append-only'); END"
            )
        )
        op.execute(
            sa.text(
                "CREATE TRIGGER trg_ile_observation_records_reject_delete "
                "BEFORE DELETE ON ile_observation_records BEGIN "
                "SELECT RAISE(ABORT, 'ILE evidence history is append-only'); END"
            )
        )
        op.execute(
            sa.text(
                "CREATE TRIGGER trg_ile_observation_withdrawals_reject_update "
                "BEFORE UPDATE ON ile_observation_withdrawals BEGIN "
                "SELECT RAISE(ABORT, 'ILE evidence history is append-only'); END"
            )
        )
        op.execute(
            sa.text(
                "CREATE TRIGGER trg_ile_observation_withdrawals_reject_delete "
                "BEFORE DELETE ON ile_observation_withdrawals BEGIN "
                "SELECT RAISE(ABORT, 'ILE evidence history is append-only'); END"
            )
        )
    elif dialect == "postgresql":
        op.execute(
            """
            CREATE FUNCTION reject_ile_evidence_mutation() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'ILE evidence history is append-only';
            END;
            $$
            """
        )
        op.execute(
            "CREATE TRIGGER trg_ile_observation_records_reject_mutation "
            "BEFORE UPDATE OR DELETE ON ile_observation_records "
            "FOR EACH ROW EXECUTE FUNCTION reject_ile_evidence_mutation()"
        )
        op.execute(
            "CREATE TRIGGER trg_ile_observation_withdrawals_reject_mutation "
            "BEFORE UPDATE OR DELETE ON ile_observation_withdrawals "
            "FOR EACH ROW EXECUTE FUNCTION reject_ile_evidence_mutation()"
        )


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_ile_observation_records_reject_update"))
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_ile_observation_records_reject_delete"))
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_ile_observation_withdrawals_reject_update"))
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_ile_observation_withdrawals_reject_delete"))
    elif dialect == "postgresql":
        op.execute(
            "DROP TRIGGER IF EXISTS trg_ile_observation_records_reject_mutation "
            "ON ile_observation_records"
        )
        op.execute(
            "DROP TRIGGER IF EXISTS trg_ile_observation_withdrawals_reject_mutation "
            "ON ile_observation_withdrawals"
        )
    if dialect == "postgresql":
        op.execute("DROP FUNCTION IF EXISTS reject_ile_evidence_mutation()")

    op.drop_index("ix_ile_withdrawal_tenant", table_name="ile_observation_withdrawals")
    op.drop_table("ile_observation_withdrawals")
    op.drop_index("ix_ile_observation_tenant_event", table_name="ile_observation_records")
    op.drop_table("ile_observation_records")
