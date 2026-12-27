-- sql/steps/158.undo.sql · the way back of step 158 with the functions of step 157, by hand only. migrate does not read it.
-- What it does: every kept answer of the receipt table is written back as the core fact step 157 reads ({kind: receipt, request, ops,
-- answer} on the caller's node, by the caller, at its time; one already there is left), and the six functions step 158 replaced get
-- their step-157 bodies back, same signatures, settings and grants. The tables, functions and triggers step 158 added stay, unused.
-- Counters keep what they counted; from here on a use is a fact again.
-- When: the functions of step 157 are to come back while the database stays. Run it as the migrating role, then once more the copy, for
-- a write that began before and kept its answer after:
--   psql "$ADMIN_DSN" -v ON_ERROR_STOP=1 -1 -f core/sql/steps/158.undo.sql
--   psql "$ADMIN_DSN" -c "SELECT core_receipt_back()"
--   psql "$ADMIN_DSN" -c "DELETE FROM brain_deploy.schema_version WHERE seq = 158"
-- from_step: 158 · to_sql: e19b309aff56a2e1 (step 160's core/sql)
-- Cost: one fact for each kept answer, once; nothing for each write while step 158 runs.
RESET ROLE;
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
GRANT SELECT ON receipt TO core_rec;
SET LOCAL ROLE core_rec;
-- the kept answers as step 157 reads them; how many it wrote
CREATE OR REPLACE FUNCTION core_receipt_back() RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
  INSERT INTO public.fact (node, body, source, by, at)
    SELECT r.caller, jsonb_build_object('kind', 'receipt', 'request', r.request, 'ops', r.ops, 'answer', r.answer), 'core', r.caller, r.at
      FROM public.receipt r
    ON CONFLICT DO NOTHING;                                -- fact_once: one that is there is left
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END$$;
REVOKE EXECUTE ON FUNCTION core_receipt_back() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_receipt_back() TO core_owner;
SET LOCAL ROLE core_owner;
LOCK TABLE receipt IN SHARE MODE;                         -- no answer is kept in the table while it is copied and the writer changes
SELECT core_receipt_back();
SET LOCAL ROLE core_rec;
CREATE OR REPLACE FUNCTION core_receipt(rid text, ops text, answer jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF rid IS NULL OR rid !~ '^[A-Za-z0-9._:-]{8,128}$' OR ops IS NULL OR ops !~ '^[0-9a-f]{64}$' OR jsonb_typeof(answer) IS DISTINCT FROM 'array' THEN
    RAISE EXCEPTION 'a receipt names a request id, the hash of what was sent and the answer' USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.fact (node, body, source)
    VALUES (public.core_caller(), jsonb_build_object('kind', 'receipt', 'request', rid, 'ops', ops, 'answer', answer), 'core');
END$$;
SET LOCAL ROLE core_owner;
REVOKE SELECT ON receipt FROM core_rec;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_receipt_of(rid text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.body - 'kind' - 'request' FROM public.fact f
   WHERE f.node = public.core_caller() AND f.by = public.core_caller() AND f.source = 'core' AND f.body->>'kind' = 'receipt'
     AND (CASE f.body->>'kind' WHEN 'hook' THEN f.body->>'event_id' ELSE f.body->>'request' END) = rid
$$;

CREATE OR REPLACE FUNCTION fact_meter() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text := NEW.body->>'meter'; a bigint; u bigint; l bigint;
BEGIN
  IF k IS NULL THEN RETURN NEW; END IF;
  IF NEW.body ? 'limit' THEN
    INSERT INTO public.meter (node, key, lim) VALUES (NEW.node, k, (NEW.body->>'limit')::bigint)
      ON CONFLICT (node, key) DO UPDATE SET lim = EXCLUDED.lim;
    RETURN NEW;
  END IF;
  a := (NEW.body->>'use')::bigint;
  IF a IS NULL THEN RETURN NEW; END IF;
  UPDATE public.meter SET used = used + a WHERE node = NEW.node AND key = k AND used + a <= lim;   -- waits for the row lock, then re-checks
  IF NOT FOUND THEN
    SELECT used, lim INTO u, l FROM public.meter WHERE node = NEW.node AND key = k;
    IF NOT FOUND THEN RAISE EXCEPTION 'no limit declared for meter %', k USING ERRCODE = 'VX002'; END IF;
    RAISE EXCEPTION 'over limit: used % + % > limit %', u, a, l USING ERRCODE = 'VX001';
  END IF;
  RETURN NEW;
END$$;

CREATE OR REPLACE FUNCTION core_cap_charge(node uuid, key text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE cap bigint;
BEGIN
  IF NOT public.core_may_see(node) OR key !~ '^loop-changes-[0-9-]+$' THEN RAISE EXCEPTION 'no such cap' USING ERRCODE = '42501'; END IF;
  SELECT CASE WHEN jsonb_typeof(f.body->'limit') = 'number' THEN (f.body->>'limit')::bigint END INTO cap FROM public.fact f
   WHERE f.node = core_cap_charge.node AND f.body->>'kind' = 'loop-cap' AND public.core_operator_member(f.by) ORDER BY f.id DESC LIMIT 1;
  IF cap IS NULL THEN RAISE EXCEPTION 'no daily cap declared by the operator' USING ERRCODE = 'VX002'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.meter m WHERE m.node = core_cap_charge.node AND m.key = core_cap_charge.key AND m.lim = cap) THEN
    INSERT INTO public.fact (node, body, source) VALUES (core_cap_charge.node, jsonb_build_object('meter', key, 'limit', cap), 'brain-api:loop-cap');
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (core_cap_charge.node, jsonb_build_object('meter', key, 'use', 1), 'brain-api:loop-cap');
END$$;

CREATE OR REPLACE FUNCTION core_setting_defaults() RETURNS TABLE (key text, fallback jsonb) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  VALUES
    ('worker_on', 'true'::jsonb),
    ('broker_identity', 'null'::jsonb),
    ('own_hosts', '[]'::jsonb),
    ('operator_email', 'null'::jsonb),
    ('runs_keep_days', 'null'::jsonb),
    ('write_rules_enforce', '[]'::jsonb),
    ('one_setup', 'true'::jsonb),
    ('fills_on', 'false'::jsonb),
    ('lists_fill_on', 'true'::jsonb) $$;

CREATE OR REPLACE FUNCTION core_setting_set(k text, v jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE was jsonb;
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN          -- a member of the operator's group
    RAISE EXCEPTION 'only the operator changes a core setting' USING ERRCODE = '42501';
  END IF;
  IF k = 'worker_on' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'worker_on is true or false' USING ERRCODE = '22023'; END IF;
  ELSIF k = 'broker_identity' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'string'
           AND v #>> '{}' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') THEN
      RAISE EXCEPTION 'broker_identity is an identity id or null' USING ERRCODE = '22023';
    END IF;
    IF v <> 'null'::jsonb AND NOT public.core_broker_ok((v #>> '{}')::uuid) THEN
      RAISE EXCEPTION 'the broker is never the operator, nor a member of the operator''s group or of a group that administers "all"'
        USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'own_hosts' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'array' OR jsonb_array_length(v) > 16 OR EXISTS (SELECT 1 FROM jsonb_array_elements(v) x
         WHERE jsonb_typeof(x) <> 'string' OR length(x #>> '{}') > 253
            OR x #>> '{}' !~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') THEN
      RAISE EXCEPTION 'own_hosts is a list of at most 16 lowercase host names' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'operator_email' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'string' AND length(v #>> '{}') <= 254
           AND v #>> '{}' ~ '^[a-z0-9.!#$%&''*+/=?^_`{|}~-]{1,64}@[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') THEN
      RAISE EXCEPTION 'operator_email is one lowercase address, or null' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'one_setup' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'one_setup is true or false' USING ERRCODE = '22023'; END IF;
  ELSIF k = 'runs_keep_days' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'number' AND v #>> '{}' ~ '^[1-9][0-9]{0,3}$') THEN
      RAISE EXCEPTION 'runs_keep_days is a whole number of days from 1 to 9999, or null' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'write_rules_enforce' THEN                  -- write-rules-enforce: the classes whose declared rules decide, a list
    IF jsonb_typeof(v) IS DISTINCT FROM 'array' OR jsonb_array_length(v) > 6 OR EXISTS (SELECT 1 FROM jsonb_array_elements(v) x
         WHERE jsonb_typeof(x) <> 'string' OR x #>> '{}' NOT IN ('automation', 'task', 'elevated', 'connector', 'open', 'plain')) THEN
      RAISE EXCEPTION 'write_rules_enforce is a list of session classes' USING ERRCODE = '22023';
    END IF;
    -- write-brake (enforce-switch): each class once; a fenced class (open, connector) only once its lift rows are there, or
    -- enforcing it would drop its lifts (rules-lifts): open needs a see lift, connector a see lift and a filing lift; per kind, brain-api
    -- first asks core_write_missing_lifts with own_keys.KINDS (v_setting), this check stays the database's own floor
    IF (SELECT count(DISTINCT x #>> '{}') FROM jsonb_array_elements(v) x) <> jsonb_array_length(v) THEN
      RAISE EXCEPTION 'write_rules_enforce names each class once' USING ERRCODE = '22023';
    END IF;
    IF v ? 'open' AND NOT public.core_write_has_lift('open', 2, NULL) THEN
      RAISE EXCEPTION 'open is enforced only once its see lift rows are landed' USING ERRCODE = '22023';
    END IF;
    IF v ? 'connector' AND NOT (public.core_write_has_lift('connector', 2, NULL) AND public.core_write_has_lift('connector', 5, NULL)) THEN
      RAISE EXCEPTION 'connector is enforced only once its see and filing lift rows are landed' USING ERRCODE = '22023';
    END IF;
    IF public.core_operator_group() IS NOT NULL THEN
      RAISE EXCEPTION 'write_rules_enforce is changed by whoever runs the database, not by a session' USING ERRCODE = '42501';
    END IF;
  ELSIF k = 'fills_on' THEN                           -- the fills take room beside the old tables: whoever runs the database decides
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'fills_on is true or false' USING ERRCODE = '22023'; END IF;
    IF public.core_operator_group() IS NOT NULL THEN
      RAISE EXCEPTION 'fills_on is changed by whoever runs the database, not by a session' USING ERRCODE = '42501';
    END IF;
  ELSIF k = 'lists_fill_on' THEN                      -- the one fill fills_on does not hold: its own stop
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'lists_fill_on is true or false' USING ERRCODE = '22023'; END IF;
    IF public.core_operator_group() IS NOT NULL THEN
      RAISE EXCEPTION 'lists_fill_on is changed by whoever runs the database, not by a session' USING ERRCODE = '42501';
    END IF;
  ELSE
    RAISE EXCEPTION 'no core setting %', k USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.core_setting (key, value) VALUES (k, v) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
END$$;
