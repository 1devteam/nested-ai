-- SIM-02 synthetic schema. Only the disposable qualification database.
CREATE SCHEMA sim02;
CREATE TABLE sim02.command (
 tenant_id text NOT NULL, command_id text NOT NULL,
 state text NOT NULL CHECK (state IN ('queued','claimed','executing','awaiting_external','reconciliation_required','succeeded','failed','cancelled')),
 version integer NOT NULL DEFAULT 0 CHECK(version>=0),
 generation integer NOT NULL DEFAULT 0, worker_id text, lease_until timestamptz,
 acceptance_digest text, acceptance_version integer,
 cancel_request_id text, cancel_version integer, disposition text,
 terminal_receipt_id text, terminal_digest text,
 PRIMARY KEY(tenant_id,command_id)
);
CREATE TABLE sim02.required_effect (
 tenant_id text, command_id text, effect_id text,
 PRIMARY KEY(tenant_id,command_id,effect_id),
 FOREIGN KEY(tenant_id,command_id) REFERENCES sim02.command
);
CREATE TABLE sim02.effect_intent (
 tenant_id text, command_id text, effect_id text, generation integer NOT NULL,
 outcome text NOT NULL CHECK(outcome IN ('intent','SUCCESS','NO_EFFECT')),
 PRIMARY KEY(tenant_id,command_id,effect_id),
 FOREIGN KEY(tenant_id,command_id,effect_id) REFERENCES sim02.required_effect
);
CREATE TABLE sim02.receipt (
 tenant_id text, receipt_id text, command_id text NOT NULL, effect_id text NOT NULL,
 outcome text NOT NULL CHECK(outcome IN ('SUCCESS','NO_EFFECT')), content_digest text NOT NULL,
 provenance text NOT NULL,
 PRIMARY KEY(tenant_id,receipt_id), UNIQUE(tenant_id,command_id,effect_id),
 FOREIGN KEY(tenant_id,command_id,effect_id) REFERENCES sim02.effect_intent
);
CREATE TABLE sim02.cancellation_request (
 tenant_id text, command_id text, request_id text, principal_id text NOT NULL, reason text NOT NULL,
 PRIMARY KEY(tenant_id,command_id,request_id),
 FOREIGN KEY(tenant_id,command_id) REFERENCES sim02.command
);
CREATE TABLE sim02.domain_event (
 tenant_id text, command_id text, aggregate_version integer, type text NOT NULL,
 PRIMARY KEY(tenant_id,command_id,aggregate_version),
 FOREIGN KEY(tenant_id,command_id) REFERENCES sim02.command
);
-- The probe uses one repository writer with separate read-only/submit roles.
-- Legal transition enforcement is intentionally in the common repository boundary.
CREATE VIEW sim02.projection AS
 SELECT c.tenant_id,c.command_id,c.state AS canonical_state,
 c.cancel_request_id IS NOT NULL AS cancellation_requested,c.disposition,
 c.state IN ('succeeded','failed','cancelled') AS terminal,
 (SELECT count(*) FROM sim02.effect_intent e WHERE e.tenant_id=c.tenant_id AND e.command_id=c.command_id AND e.outcome='SUCCESS') AS successful_effects
 FROM sim02.command c;
