"""Harden existing core identity, evidence and approval state. No new tables."""
from alembic import op

revision="f10cc01a0001"
down_revision="f04ec04a0001"
branch_labels=None
depends_on=None

def upgrade():
    op.execute("""
    CREATE FUNCTION nested_core_envelope_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF NEW.bucket='commands' THEN
        IF OLD.body->'tenant' IS DISTINCT FROM NEW.body->'tenant'
          OR OLD.body->'principal' IS DISTINCT FROM NEW.body->'principal'
          OR OLD.body->'intent' IS DISTINCT FROM NEW.body->'intent'
          OR OLD.body->'intent_digest' IS DISTINCT FROM NEW.body->'intent_digest'
          OR OLD.body->'authorization' IS DISTINCT FROM NEW.body->'authorization'
          OR OLD.body->'expires' IS DISTINCT FROM NEW.body->'expires'
          OR (NEW.body->>'version')::integer < (OLD.body->>'version')::integer
          OR (NEW.body->>'generation')::integer < (OLD.body->>'generation')::integer
        THEN RAISE EXCEPTION 'immutable command envelope'; END IF;
        IF OLD.body->>'state' IN ('succeeded','failed','cancelled')
           AND OLD.body IS DISTINCT FROM NEW.body
        THEN RAISE EXCEPTION 'terminal command is immutable'; END IF;
      ELSIF NEW.bucket='effects' THEN
        IF (OLD.body - 'outcome') IS DISTINCT FROM (NEW.body - 'outcome')
           OR (OLD.body->>'outcome'<>'intent' AND OLD.body IS DISTINCT FROM NEW.body)
        THEN RAISE EXCEPTION 'immutable effect identity or outcome'; END IF;
      ELSIF NEW.bucket='schedules' THEN
        IF OLD.body->'principal' IS DISTINCT FROM NEW.body->'principal'
          OR OLD.body->'intent' IS DISTINCT FROM NEW.body->'intent'
          OR OLD.body->'intent_digest' IS DISTINCT FROM NEW.body->'intent_digest'
          OR (NEW.body->>'count')::integer < (OLD.body->>'count')::integer
        THEN RAISE EXCEPTION 'immutable schedule binding or cursor'; END IF;
      ELSIF NEW.bucket='reservations' THEN
        IF OLD.body->'authorized' IS DISTINCT FROM NEW.body->'authorized'
           OR OLD.body->'tenant' IS DISTINCT FROM NEW.body->'tenant'
           OR (NEW.body->>'remaining')::bigint < 0
           OR (NEW.body->>'remaining')::bigint > (OLD.body->>'remaining')::bigint
        THEN RAISE EXCEPTION 'immutable liability or invalid release'; END IF;
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER nested_core_envelope BEFORE UPDATE ON execution_records
      FOR EACH ROW EXECUTE FUNCTION nested_core_envelope_guard();
    """)
    op.execute("""
    CREATE FUNCTION nested_governance_evidence_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_TABLE_NAME='event_store' THEN RAISE EXCEPTION 'event projection is append only'; END IF;
      IF OLD.event_type IN ('scoped_execution_decision','approval_transition','policy_transition')
      THEN RAISE EXCEPTION 'scoped governance evidence is append only'; END IF;
      IF TG_OP='DELETE' THEN RETURN OLD; END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER nested_governance_evidence BEFORE UPDATE OR DELETE ON governance_audit_events
      FOR EACH ROW EXECUTE FUNCTION nested_governance_evidence_guard();
    CREATE TRIGGER nested_event_evidence BEFORE UPDATE OR DELETE ON event_store
      FOR EACH ROW EXECUTE FUNCTION nested_governance_evidence_guard();
    """)
    op.execute("""
    CREATE FUNCTION nested_approval_scope_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF OLD.request_type<>'scoped_execution' THEN
        IF TG_OP='DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
      END IF;
      IF TG_OP='DELETE' THEN RAISE EXCEPTION 'scoped approval history is retained'; END IF;
      IF OLD.tenant_id<>NEW.tenant_id OR OLD.asset_id<>NEW.asset_id
        OR OLD.request_type<>NEW.request_type OR OLD.requested_by<>NEW.requested_by
        OR OLD.context::jsonb IS DISTINCT FROM NEW.context::jsonb
        OR OLD.required_authority<>NEW.required_authority
        OR OLD.expires_at IS DISTINCT FROM NEW.expires_at
        OR (OLD.status::text IN ('rejected','expired') AND OLD.status<>NEW.status)
        OR (OLD.status::text='approved' AND NEW.status::text NOT IN ('approved','expired'))
        OR (OLD.status::text='approved' AND OLD.approved_by IS DISTINCT FROM NEW.approved_by)
        OR (NEW.status::text='approved' AND (NEW.approved_by IS NULL OR NEW.approved_by=NEW.requested_by))
      THEN RAISE EXCEPTION 'immutable approval scope or invalid transition'; END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER nested_approval_scope BEFORE UPDATE OR DELETE ON governance_approvals
      FOR EACH ROW EXECUTE FUNCTION nested_approval_scope_guard();
    """)

def downgrade():
    raise RuntimeError("Core integrity constraints require an explicitly planned migration")
