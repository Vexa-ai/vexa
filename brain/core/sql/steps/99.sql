-- deploy/migrations/99.sql . step 98 -> 99 (core/sql/89-rule-broker.sql, rule-broker, 18 Dec 2026), **NODATA**: security.
-- core_rule_connections re-bodied in place, same signature, settings and grants: when the core setting broker_identity is unset (JSON
-- null) it reads core.broker, the deploy's broker brain-api sets on each transaction (server.tx, BROKER_IDENTITY_ENV), so the write
-- rules' "connections" holder is the broker brain-api uses, from one source. No table, column, trigger or row is touched.
-- Why: the rules-lifts rows' parity run found the lift rows and LIFTS disagree in 22 cases on a deploy that names the broker by env
-- alone. Code: brain-api of this step sets core.broker; code of steps 56..98 does not, so on it the function reads the setting only,
-- as at step 98 (the rows are read only for an enforced open or connector class, and neither is enforced).
-- Undo: core_rule_connections as core/sql/78-write-rule-lifts.sql has it.
-- from_sql: 3130729f85ab63cf
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_rule_connections() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v jsonb; e text; b uuid;
BEGIN
  SELECT s.value INTO v FROM public.core_settings() s WHERE s.key = 'broker_identity';
  IF v IS NULL OR jsonb_typeof(v) = 'null' THEN                -- unset: the deploy's broker, as brain-api falls back to it
    e := nullif(current_setting('core.broker', true), '');
    IF e IS NULL THEN RETURN NULL; END IF;
    v := to_jsonb(e);
  END IF;
  IF jsonb_typeof(v) <> 'string' OR NOT (v #>> '{}') ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN RETURN NULL; END IF;
  b := (v #>> '{}')::uuid;
  RETURN CASE WHEN public.core_broker_ok(b) THEN b END;
END$$;
