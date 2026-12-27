-- Core settings: read by anyone, set by an operator, in effect at once.
--   worker_on             the worker runs automations
--   broker_identity       the identity connections are used as; never an operator's
--   own_hosts             this deployment's own serving host names; no package declares one of them
--   operator_email        the address the first operator was named by at install
--   runs_keep_days        how many days a run of an automation is kept after it ended (work/runs.sql); null: every run is kept
--   answers_keep_days     how many days the answer to a request is kept for a resend (records/history.sql); null: every one is kept
--   meters_keep_days      how many days a day's counter is kept after its day (work/limits.sql); null: every one is kept
--   write_rules_enforce   the classes of session whose declared write rules decide (access/rules.sql)
--   one_setup             a release of a package in force keeps its Setup and files only what is new to it (packages/apply.sql); off: each version a Setup
--   fills_on              the fills of older records into the new tables run (records/fill-may.sql); off: none runs, none ends
--   life_used             openings of records are counted as uses, and kinds whose Type states stale_days may be marked stale
--                         (records/used.sql); off: neither
--   find_reads_search_doc a find with words takes its candidates from the search table (reading/find-doc.sql); on only once its fill is done
-- The table keeps only what somebody set; a key that is not listed in core_setting_defaults is not a setting.
SET ROLE core_owner;

CREATE FUNCTION core_setting_defaults() RETURNS TABLE (key text, fallback jsonb) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  VALUES
    ('worker_on', 'true'::jsonb),
    ('broker_identity', 'null'::jsonb),
    ('own_hosts', '[]'::jsonb),
    ('operator_email', 'null'::jsonb),
    ('runs_keep_days', 'null'::jsonb),
    ('write_rules_enforce', '[]'::jsonb),
    ('one_setup', 'true'::jsonb),
    ('fills_on', 'false'::jsonb),
    ('lists_fill_on', 'true'::jsonb),
    ('fills_on', 'false'::jsonb),
    ('answers_keep_days', 'null'::jsonb),
    ('meters_keep_days', 'null'::jsonb),
    ('write_rules_enforce', '[]'::jsonb),
    ('life_used', 'false'::jsonb),
    ('find_reads_search_doc', 'false'::jsonb) $$;

-- every core setting: (key, value set, default)
CREATE FUNCTION core_settings() RETURNS TABLE (key text, value jsonb, fallback jsonb) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT d.key, s.value, d.fallback
    FROM public.core_setting_defaults() d LEFT JOIN public.core_setting s ON s.key = d.key ORDER BY d.key $$;

CREATE FUNCTION core_setting_get(k text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record;
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN RAISE EXCEPTION 'only the operator reads a core setting' USING ERRCODE = '42501'; END IF;
  SELECT s.key, s.value, s.fallback INTO r FROM public.core_settings() s WHERE s.key = k;
  IF NOT FOUND THEN RAISE EXCEPTION 'no core setting %', k USING ERRCODE = '22023'; END IF;
  RETURN jsonb_build_object('key', r.key, 'value', coalesce(r.value, r.fallback), 'default', r.fallback);
END$$;

-- The connections identity may hold no operator rights: never the operator, never the operator's group or a member of it, never a group
-- that administers "all" or a member of one. The API reads this again at every use.
CREATE FUNCTION core_broker_ok(b uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT b IS NOT NULL AND b IS DISTINCT FROM public.core_operator() AND b IS DISTINCT FROM public.core_operator_group()
     AND NOT public.core_operator_member(b)
     AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.dst = '00000000-0000-0000-0000-000000000001' AND a.kind = 3
                        AND a.src <> '00000000-0000-0000-0000-000000000001' AND (a.until IS NULL OR a.until > now())
                        AND (a.src = b OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = b AND c.kind = 1 AND c.anc = a.src))) $$;

-- write_rules_enforce names each class once, and takes open or connector only while the lifts those classes need are declared:
-- otherwise enforcing them would drop those lifts. While the operators have their group, no session changes it.
CREATE FUNCTION core_setting_set(k text, v jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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
  ELSIF k = 'life_used' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'life_used is true or false' USING ERRCODE = '22023'; END IF;
  ELSIF k IN ('runs_keep_days', 'answers_keep_days', 'meters_keep_days') THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'number' AND v #>> '{}' ~ '^[1-9][0-9]{0,3}$') THEN
      RAISE EXCEPTION '% is a whole number of days from 1 to 9999, or null', k USING ERRCODE = '22023';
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
  ELSIF k = 'find_reads_search_doc' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'find_reads_search_doc is true or false' USING ERRCODE = '22023'; END IF;
    IF v = 'true'::jsonb AND NOT EXISTS (SELECT 1 FROM public.search_doc_fill f WHERE f.done) THEN
      RAISE EXCEPTION 'find_reads_search_doc goes on only once the search table''s fill is done' USING ERRCODE = '22023';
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

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_setting_defaults(), core_settings(), core_setting_get(text), core_broker_ok(uuid), core_setting_set(text, jsonb)
 TO core_app;
