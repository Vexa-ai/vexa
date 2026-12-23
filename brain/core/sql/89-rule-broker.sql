-- core/sql/89-rule-broker.sql . rule-broker (18 Dec 2026, security): the write rules' "connections" holder is the broker brain-api
-- itself uses. brain-api reads the broker from the core setting broker_identity and, when that is unset (JSON null), from the deploy's
-- BRAIN_BROKER_IDENTITY (server.core_setting, chart broker.identity). core_rule_connections (78-write-rule-lifts.sql) read the setting
-- only, so on a deploy that names the broker by the env alone the lift rows saw no broker while open_guard's LIFTS did: 4 narrowings
-- (own_see) and 18 widenings (connector filing into a collection the broker holds) in the step-99 parity run, once a class is enforced.
-- Now one source: the setting when it is not null, else core.broker, the value brain-api's tx() sets on every transaction it opens
-- (server.BROKER_IDENTITY_ENV, '' when the deploy names none; deploy/bin/codegate pins that one place). Same checks after either:
-- a lower-case uuid, and core_broker_ok (no operator rights), read at every use. A garbage setting stays garbage (no broker), as in
-- brain-api, where a set value is never replaced by the env. Functions only: no table or row touched.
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
