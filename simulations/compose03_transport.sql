-- Disposable delivery evidence. Domain event rows are the outbox; never duplicate domain state.
CREATE SCHEMA compose03_transport;
CREATE TABLE compose03_transport.publication (
 event_key text PRIMARY KEY REFERENCES compose03_relational.events(key),
 stream text NOT NULL, stream_sequence bigint NOT NULL CHECK(stream_sequence>0),
 acknowledged_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE compose03_transport.inbox (
 consumer text NOT NULL, event_key text NOT NULL REFERENCES compose03_relational.events(key),
 PRIMARY KEY(consumer,event_key)
);
CREATE TABLE compose03_transport.cursor (
 consumer text NOT NULL, tenant text NOT NULL, command text NOT NULL,
 version integer NOT NULL CHECK(version>0),
 PRIMARY KEY(consumer,tenant,command),
 FOREIGN KEY(tenant,command,version) REFERENCES compose03_relational.events(tenant_id,command,version)
);

-- Durable consumer gap evidence, not another domain-state authority.
CREATE TABLE compose03_transport.delivery_gap (
 consumer text NOT NULL, event_key text NOT NULL REFERENCES compose03_relational.events(key),
 attempts integer NOT NULL CHECK(attempts>0),
 status text NOT NULL CHECK(status IN ('deferred','exhausted','resolved')),
 PRIMARY KEY(consumer,event_key)
);
