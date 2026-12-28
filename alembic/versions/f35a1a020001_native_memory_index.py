"""Index immutable ILE evidence without rewriting observations."""
from alembic import op
import sqlalchemy as sa

revision = "f35a1a020001"
down_revision = "f26a1a020001"
branch_labels = None
depends_on = None

def upgrade():
    from backend.ile_engine.memory_index import decode_observation, structure
    table = op.create_table(
        "ile_observation_index",
        sa.Column("tenant_id",sa.String(50),primary_key=True),
        sa.Column("identity",sa.String(256),primary_key=True),
        sa.Column("structure",sa.JSON(),nullable=False),
        sa.ForeignKeyConstraint(["tenant_id","identity"],
            ["ile_observation_records.tenant_id","ile_observation_records.identity"],
            name="fk_ile_index_observation",ondelete="RESTRICT"),
    )
    conn=op.get_bind()
    # Backfill from source rows while the original immutable tables are untouched.
    rows=conn.execute(sa.text("SELECT tenant_id, identity, payload FROM ile_observation_records ORDER BY id").columns(payload=sa.JSON()))
    for batch in rows.partitions(128):
        conn.execute(table.insert(), [
            {"tenant_id":r.tenant_id,"identity":r.identity,
             "structure":structure(decode_observation(r.payload))} for r in batch
        ])
    if conn.dialect.name=="postgresql":
        op.execute("CREATE TRIGGER trg_ile_index_reject_mutation BEFORE UPDATE OR DELETE ON ile_observation_index FOR EACH ROW EXECUTE FUNCTION reject_ile_evidence_mutation()")
    elif conn.dialect.name=="sqlite":
        for verb in ("UPDATE","DELETE"):
            op.execute(f"CREATE TRIGGER trg_ile_index_reject_{verb.lower()} BEFORE {verb} ON ile_observation_index BEGIN SELECT RAISE(ABORT, 'ILE index is append-only'); END")

def downgrade():
    # Projection only; canonical source history and withdrawal markers survive.
    op.drop_table("ile_observation_index")
