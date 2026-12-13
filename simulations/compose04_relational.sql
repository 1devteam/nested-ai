-- Disposable extension of R2. No second command-state store.
CREATE TABLE compose03_relational.plans (
 key text PRIMARY KEY, tenant text NOT NULL, principal text NOT NULL,
 nodes jsonb NOT NULL CHECK(jsonb_typeof(nodes)='object' AND nodes<>'{}'::jsonb),
 cap bigint NOT NULL CHECK(cap>=0),
 UNIQUE(tenant,key,principal),
 FOREIGN KEY(tenant,key,principal) REFERENCES compose03_relational.commands(tenant,key,principal)
);
CREATE TABLE compose03_relational.bindings (
 key text PRIMARY KEY, tenant text NOT NULL, principal text NOT NULL,
 parent text NOT NULL, task text NOT NULL CHECK(task<>''), child text NOT NULL UNIQUE,
 UNIQUE(parent,task), CHECK(parent<>child),
 FOREIGN KEY(tenant,parent,principal) REFERENCES compose03_relational.plans(tenant,key,principal),
 FOREIGN KEY(tenant,child,principal) REFERENCES compose03_relational.commands(tenant,key,principal)
);
CREATE TRIGGER immutable_plans BEFORE UPDATE OR DELETE ON compose03_relational.plans
 FOR EACH ROW EXECUTE FUNCTION compose03_relational.immutable_row();
CREATE TRIGGER immutable_bindings BEFORE UPDATE OR DELETE ON compose03_relational.bindings
 FOR EACH ROW EXECUTE FUNCTION compose03_relational.immutable_row();
-- One statement snapshot per operation; only plans and bindings for requested parent.
CREATE FUNCTION compose03_relational.workforce_snapshot(p_parent text) RETURNS jsonb
 LANGUAGE sql STABLE SET search_path=compose03_relational,pg_catalog AS $$
 SELECT jsonb_build_object(
 'plans',COALESCE((SELECT jsonb_object_agg(key,to_jsonb(p)-'key') FROM plans p WHERE key=p_parent),'{}'::jsonb),
 'bindings',COALESCE((SELECT jsonb_object_agg(key,to_jsonb(child)) FROM bindings WHERE parent=p_parent),'{}'::jsonb));
$$;
