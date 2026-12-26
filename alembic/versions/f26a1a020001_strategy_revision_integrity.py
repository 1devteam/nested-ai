"""Preserve canonical schedule envelope while allowing audited monotone strategy revision."""
from alembic import op

revision="f26a1a020001"
down_revision="f10cc01a0001"
branch_labels=None
depends_on=None

def upgrade():
    op.execute("""
    CREATE OR REPLACE FUNCTION nested_core_envelope_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    DECLARE
      prior_history jsonb;
      next_history jsonb;
      item jsonb;
      auth jsonb;
      scope jsonb;
      b jsonb;
      old_strategy jsonb;
      new_strategy jsonb;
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
           OR OLD.body->'cap' IS DISTINCT FROM NEW.body->'cap'
           OR (NEW.body->>'count')::integer < (OLD.body->>'count')::integer
        THEN RAISE EXCEPTION 'immutable schedule binding or cursor'; END IF;
        IF OLD.body->'intent' IS DISTINCT FROM NEW.body->'intent'
           OR OLD.body->'intent_digest' IS DISTINCT FROM NEW.body->'intent_digest' THEN
          prior_history=COALESCE(OLD.body->'strategy_history','[]'::jsonb);
          next_history=NEW.body->'strategy_history';
          old_strategy=OLD.body#>'{intent,economic_cycle,strategy}';
          new_strategy=NEW.body#>'{intent,economic_cycle,strategy}';
          IF jsonb_typeof(old_strategy) IS DISTINCT FROM 'object'
             OR jsonb_typeof(new_strategy) IS DISTINCT FROM 'object'
             OR jsonb_typeof(next_history) IS DISTINCT FROM 'array'
             OR jsonb_array_length(next_history) IS DISTINCT FROM jsonb_array_length(prior_history)+1
             OR (next_history - (jsonb_array_length(next_history)-1)) IS DISTINCT FROM prior_history
             OR (NEW.body->>'revision')::integer IS DISTINCT FROM (OLD.body->>'revision')::integer+1
             OR (new_strategy->>'revision')::integer IS DISTINCT FROM (old_strategy->>'revision')::integer+1
             OR new_strategy->'objective' IS DISTINCT FROM old_strategy->'objective'
             OR (OLD.body - 'intent' - 'intent_digest' - 'revision' - 'strategy_history' - 'metadata') IS DISTINCT FROM
                (NEW.body - 'intent' - 'intent_digest' - 'revision' - 'strategy_history' - 'metadata')
             OR ((OLD.body->'intent') - 'economic_cycle') IS DISTINCT FROM ((NEW.body->'intent') - 'economic_cycle')
             OR ((OLD.body#>'{intent,economic_cycle}') - 'strategy') IS DISTINCT FROM ((NEW.body#>'{intent,economic_cycle}') - 'strategy')
             OR ((OLD.body->'metadata') - 'mission_payload') IS DISTINCT FROM ((NEW.body->'metadata') - 'mission_payload')
             OR NEW.body#>'{metadata,mission_payload}' IS DISTINCT FROM jsonb_build_object('economic_cycle',NEW.body#>'{intent,economic_cycle}')
          THEN RAISE EXCEPTION 'invalid strategic revision envelope'; END IF;
          item=next_history->(jsonb_array_length(next_history)-1);
          auth=item->'replacement_authorization';scope=auth->'scope';
          IF item->'revision' IS DISTINCT FROM OLD.body->'revision'
             OR item->'strategy' IS DISTINCT FROM old_strategy
             OR item->'intent_digest' IS DISTINCT FROM OLD.body->'intent_digest'
             OR item->'effective_through_sequence' IS DISTINCT FROM OLD.body->'count'
             OR auth->>'status' IS DISTINCT FROM 'allowed'
             OR scope->>'tenant' IS DISTINCT FROM NEW.tenant
             OR scope->'principal' IS DISTINCT FROM NEW.body->'principal'
             OR scope->'intent_digest' IS DISTINCT FROM NEW.body->'intent_digest'
             OR scope->>'operation' IS DISTINCT FROM 'economic_cycle'
             OR scope->'actor' IS DISTINCT FROM NEW.body#>'{metadata,agent_id}'
             OR scope#>'{strategy_objective,revision}' IS DISTINCT FROM new_strategy->'revision'
          THEN RAISE EXCEPTION 'strategy revision lacks bound authority'; END IF;
          b=(scope->>'binding')::jsonb;
          IF jsonb_typeof(b) IS DISTINCT FROM 'array'
             OR jsonb_array_length(b) IS DISTINCT FROM 4
             OR b->>0 IS DISTINCT FROM 'strategy-revision'
             OR b->>1 IS DISTINCT FROM ((NEW.id)::jsonb)->>1
             OR b->>2 IS DISTINCT FROM NEW.body->>'revision'
             OR b->>3 IS DISTINCT FROM scope#>>'{strategy_objective,digest}'
             OR NOT EXISTS (SELECT 1 FROM governance_audit_events g
                 WHERE g.id=auth->>'decision_id' AND g.tenant_id=NEW.tenant
                   AND g.actor_id=NEW.body->>'principal' AND g.asset_id=scope->>'actor'
                   AND g.event_type='scoped_execution_decision' AND g.outcome='success'
                   AND g.event_data::jsonb=auth)
          THEN RAISE EXCEPTION 'strategy revision lacks immutable audit evidence'; END IF;
        ELSE
          IF OLD.body->'revision' IS DISTINCT FROM NEW.body->'revision'
             OR OLD.body->'strategy_history' IS DISTINCT FROM NEW.body->'strategy_history'
             OR OLD.body->'metadata' IS DISTINCT FROM NEW.body->'metadata'
          THEN RAISE EXCEPTION 'immutable strategy history'; END IF;
        END IF;
      ELSIF NEW.bucket='reservations' THEN
        IF OLD.body->'authorized' IS DISTINCT FROM NEW.body->'authorized'
           OR OLD.body->'tenant' IS DISTINCT FROM NEW.body->'tenant'
           OR (NEW.body->>'remaining')::bigint < 0
           OR (NEW.body->>'remaining')::bigint > (OLD.body->>'remaining')::bigint
        THEN RAISE EXCEPTION 'immutable liability or invalid release'; END IF;
      END IF;
      RETURN NEW;
    END $$;
    """)

def downgrade():
    raise RuntimeError("Strategy revision history requires an explicitly planned downgrade")
