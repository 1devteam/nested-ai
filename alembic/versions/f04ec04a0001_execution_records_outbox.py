"""Canonical execution records and broker acknowledgement projection."""
from alembic import op
from backend.core.execution.postgres_schema import install

revision = "f04ec04a0001"
down_revision = "e6f7a8b9c0d1"
branch_labels = None
depends_on = None

def upgrade():
    install(op.get_bind())

def downgrade():
    # Deliberately do not discard an operational execution history.
    raise RuntimeError("Execution history requires an explicitly planned migration; no destructive downgrade")
