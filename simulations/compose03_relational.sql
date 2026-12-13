-- Simulation-only schema, not an application migration. No global lock row.
CREATE SCHEMA compose03_relational;
SET LOCAL search_path TO compose03_relational;
CREATE TABLE commands (
 key text PRIMARY KEY, tenant text NOT NULL, principal text NOT NULL,
 intent_digest text NOT NULL, intent jsonb NOT NULL, expires integer NOT NULL,
 state text NOT NULL CHECK(state IN ('queued','claimed','executing','awaiting_external','reconciliation_required','succeeded','failed','cancelled')),
 version integer NOT NULL CHECK(version>=0), generation integer NOT NULL CHECK(generation>=0),
 worker text, lease integer NOT NULL, cancel text, acceptance text, terminal_receipt text,
 UNIQUE(tenant,key), UNIQUE(tenant,key,principal),
 CHECK((state='succeeded')=(acceptance IS NOT NULL AND terminal_receipt IS NOT NULL))
);
CREATE TABLE keys (
 key text PRIMARY KEY, tenant_id text NOT NULL, principal_id text NOT NULL, token text NOT NULL, command text NOT NULL UNIQUE,
 UNIQUE(tenant_id,principal_id,token),
 FOREIGN KEY(tenant_id,command,principal_id) REFERENCES commands(tenant,key,principal)
);
CREATE TABLE attempts (
 key text PRIMARY KEY, tenant_id text NOT NULL, command text NOT NULL, worker text NOT NULL,
 generation integer NOT NULL CHECK(generation>0), lease integer NOT NULL,
 UNIQUE(tenant_id,command,generation),
 FOREIGN KEY(tenant_id,command) REFERENCES commands(tenant,key)
);
CREATE TABLE required_effects (
 tenant_id text NOT NULL, command text NOT NULL, effect text NOT NULL, payload jsonb NOT NULL,
 PRIMARY KEY(tenant_id,command,effect), FOREIGN KEY(tenant_id,command) REFERENCES commands(tenant,key)
);
CREATE TABLE effects (
 key text PRIMARY KEY, tenant_id text NOT NULL, command text NOT NULL, effect text NOT NULL,
 generation integer NOT NULL, digest text NOT NULL,
 outcome text NOT NULL CHECK(outcome IN ('intent','SUCCESS','NO_EFFECT')),
 UNIQUE(tenant_id,command,effect), UNIQUE(tenant_id,command,effect,generation),
 FOREIGN KEY(tenant_id,command,effect) REFERENCES required_effects,
 FOREIGN KEY(tenant_id,command,generation) REFERENCES attempts(tenant_id,command,generation)
);
CREATE TABLE receipts (
 key text PRIMARY KEY, tenant_id text NOT NULL, receipt_id text NOT NULL, command text NOT NULL, effect text NOT NULL,
 outcome text NOT NULL CHECK(outcome IN ('SUCCESS','NO_EFFECT')), digest text NOT NULL,
 provenance text NOT NULL, generation integer NOT NULL,
 UNIQUE(tenant_id,receipt_id), UNIQUE(tenant_id,command,effect),
 FOREIGN KEY(tenant_id,command,effect,generation) REFERENCES effects(tenant_id,command,effect,generation)
);
CREATE TABLE events (
 key text PRIMARY KEY, tenant_id text NOT NULL, command text NOT NULL,
 version integer NOT NULL CHECK(version>0), kind text NOT NULL,
 UNIQUE(tenant_id,command,version), FOREIGN KEY(tenant_id,command) REFERENCES commands(tenant,key)
);
CREATE TABLE schedules (
 key text PRIMARY KEY, tenant_id text NOT NULL, schedule_id text NOT NULL, principal text NOT NULL,
 cap integer NOT NULL CHECK(cap>0), count integer NOT NULL CHECK(count>=0 AND count<=cap),
 active boolean NOT NULL, deleted boolean NOT NULL CHECK(NOT deleted OR NOT active),
 revision integer NOT NULL CHECK(revision>0), intent_digest text NOT NULL,
 UNIQUE(tenant_id,key), UNIQUE(tenant_id,schedule_id), UNIQUE(tenant_id,key,principal)
);
CREATE TABLE occurrences (
 key text PRIMARY KEY, tenant_id text NOT NULL, schedule_key text NOT NULL, kind text NOT NULL CHECK(kind IN ('manual','scheduled')),
 slot text NOT NULL, command text NOT NULL UNIQUE, revision integer NOT NULL,
 principal text NOT NULL, digest text NOT NULL, sequence integer NOT NULL CHECK(sequence>0),
 UNIQUE(tenant_id,schedule_key,kind,slot), UNIQUE(tenant_id,schedule_key,sequence),
 FOREIGN KEY(tenant_id,schedule_key,principal) REFERENCES schedules(tenant_id,key,principal),
 FOREIGN KEY(tenant_id,command,principal) REFERENCES commands(tenant,key,principal)
);
CREATE FUNCTION immutable_row() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'immutable evidence row' USING ERRCODE='23514'; END; $$;
CREATE TRIGGER immutable_receipts BEFORE UPDATE OR DELETE ON receipts FOR EACH ROW EXECUTE FUNCTION immutable_row();
CREATE TRIGGER immutable_events BEFORE UPDATE OR DELETE ON events FOR EACH ROW EXECUTE FUNCTION immutable_row();
CREATE TRIGGER immutable_attempts BEFORE UPDATE OR DELETE ON attempts FOR EACH ROW EXECUTE FUNCTION immutable_row();
CREATE TRIGGER immutable_keys BEFORE UPDATE OR DELETE ON keys FOR EACH ROW EXECUTE FUNCTION immutable_row();
CREATE TRIGGER immutable_occurrences BEFORE UPDATE OR DELETE ON occurrences FOR EACH ROW EXECUTE FUNCTION immutable_row();
CREATE TRIGGER immutable_inventory BEFORE UPDATE OR DELETE ON required_effects FOR EACH ROW EXECUTE FUNCTION immutable_row();
-- Compatibility snapshot is derived, never written; one SQL statement gives a consistent view.
CREATE VIEW snapshot AS SELECT jsonb_build_object(
 'commands', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key') FROM commands t),'{}'::jsonb),
 'keys', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(command)) FROM keys),'{}'::jsonb),
 'attempts', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id') FROM attempts t),'{}'::jsonb),
 'effects', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id') FROM effects t),'{}'::jsonb),
 'receipts', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id'-'receipt_id') FROM receipts t),'{}'::jsonb),
 'events', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id') FROM events t),'{}'::jsonb),
 'schedules', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id'-'schedule_id') FROM schedules t),'{}'::jsonb),
 'occurrences', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id'-'schedule_key'-'kind'-'slot') FROM occurrences t),'{}'::jsonb)
) AS body;

-- Scope reads share a statement snapshot; no application-side full-state reconstruction.
CREATE INDEX commands_tenant_idx ON commands(tenant);
CREATE FUNCTION admission_snapshot(p_tenant text) RETURNS jsonb LANGUAGE sql STABLE SET search_path = compose03_relational, pg_catalog AS $$
 SELECT jsonb_build_object(
 'commands', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key') FROM commands t WHERE tenant = p_tenant),'{}'::jsonb),
 'keys', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(command)) FROM keys WHERE tenant_id = p_tenant),'{}'::jsonb),
 'attempts', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id') FROM attempts t WHERE FALSE),'{}'::jsonb),
 'effects', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id') FROM effects t WHERE FALSE),'{}'::jsonb),
 'receipts', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id'-'receipt_id') FROM receipts t WHERE FALSE),'{}'::jsonb),
 'events', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id') FROM events t WHERE FALSE),'{}'::jsonb),
 'schedules', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id'-'schedule_id') FROM schedules t WHERE tenant_id = p_tenant),'{}'::jsonb),
 'occurrences', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id'-'schedule_key'-'kind'-'slot') FROM occurrences t WHERE tenant_id = p_tenant),'{}'::jsonb)
);
$$;
CREATE FUNCTION command_snapshot(p_command text,p_receipt text) RETURNS jsonb LANGUAGE sql STABLE SET search_path = compose03_relational, pg_catalog AS $$
 SELECT jsonb_build_object(
 'commands', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key') FROM commands t WHERE key = p_command),'{}'::jsonb),
 'keys', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(command)) FROM keys WHERE FALSE),'{}'::jsonb),
 'attempts', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id') FROM attempts t WHERE command = p_command),'{}'::jsonb),
 'effects', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id') FROM effects t WHERE command = p_command),'{}'::jsonb),
 'receipts', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id'-'receipt_id') FROM receipts t WHERE command = p_command OR key = p_receipt),'{}'::jsonb),
 'events', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id') FROM events t WHERE command = p_command),'{}'::jsonb),
 'schedules', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id'-'schedule_id') FROM schedules t WHERE FALSE),'{}'::jsonb),
 'occurrences', COALESCE((SELECT jsonb_object_agg(key,to_jsonb(t)-'key'-'tenant_id'-'schedule_key'-'kind'-'slot') FROM occurrences t WHERE FALSE),'{}'::jsonb)
);
$$;
