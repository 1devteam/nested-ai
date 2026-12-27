"""Canonical execution records and delivery acknowledgements on the host database.

The domain state and immutable event are committed in one transaction. Delivery
acknowledgements are a rebuildable broker projection, never command authority.
"""

TABLE = "execution_records"
DELIVERY = "execution_delivery_acks"

DDL = (
    """CREATE TABLE execution_records (
        tenant varchar(50) NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
        bucket text NOT NULL CHECK (bucket IN
          ('commands','keys','attempts','effects','receipts','events','schedules','occurrences',
           'plans','bindings','books','reservations','journals','proofs','acceptances','payment_receipts')),
        id text NOT NULL, body jsonb NOT NULL,
        PRIMARY KEY (tenant,bucket,id), UNIQUE(bucket,id)
    )""",
    "CREATE TABLE execution_delivery_acks (\n        tenant varchar(50) NOT NULL, bucket "
    "text NOT NULL DEFAULT 'events' CHECK(bucket='events'),\n        event_id text NOT "
    "NULL, stream text NOT NULL, sequence bigint NOT NULL CHECK(sequence>0),\n        "
    "PRIMARY KEY(tenant,event_id),\n        FOREIGN KEY (tenant,bucket,event_id) "
    "REFERENCES execution_records(tenant,bucket,id) ON DELETE RESTRICT\n    )",
    """CREATE FUNCTION execution_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP='DELETE' THEN RAISE EXCEPTION 'execution history cannot be deleted'; END IF;
        IF OLD.bucket NOT IN ('commands','effects','schedules','reservations')
            OR OLD.tenant<>NEW.tenant OR OLD.bucket<>NEW.bucket OR OLD.id<>NEW.id
        THEN RAISE EXCEPTION 'immutable execution history'; END IF;
        RETURN NEW;
    END $$""",
    """CREATE TRIGGER execution_history_guard BEFORE UPDATE OR DELETE ON execution_records
       FOR EACH ROW EXECUTE FUNCTION execution_append_only()""",
    """CREATE FUNCTION execution_ack_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
       BEGIN RAISE EXCEPTION 'immutable broker acknowledgement'; END $$""",
    """CREATE TRIGGER execution_ack_guard BEFORE UPDATE OR DELETE ON execution_delivery_acks
       FOR EACH ROW EXECUTE FUNCTION execution_ack_append_only()""",
    "ALTER TABLE execution_records ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE execution_records FORCE ROW LEVEL SECURITY",
    "ALTER TABLE execution_delivery_acks ENABLE ROW LEVEL SECURITY",
    "ALTER TABLE execution_delivery_acks FORCE ROW LEVEL SECURITY",
    """CREATE POLICY execution_tenant ON execution_records
       USING (tenant=current_setting('nested.execution_tenant',true))
       WITH CHECK (tenant=current_setting('nested.execution_tenant',true))""",
    """CREATE POLICY execution_delivery_tenant ON execution_delivery_acks
       USING (tenant=current_setting('nested.execution_tenant',true))
       WITH CHECK (tenant=current_setting('nested.execution_tenant',true))""",
)


def install(connection):
    for statement in DDL:
        connection.exec_driver_sql(statement)
