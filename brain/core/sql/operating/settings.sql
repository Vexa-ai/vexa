-- Core settings: read by anyone, set by an operator, in effect at once. Each has a type and a default; the table core_setting keeps only
-- what somebody set, and a key that has no line here is not a setting. The terms (*_keep_days) are the ends of the machine's work.
SET ROLE core_owner;

CREATE FUNCTION core_setting_defaults() RETURNS TABLE (key text, type text, fallback jsonb, said text) LANGUAGE sql IMMUTABLE
SET search_path = pg_catalog, pg_temp AS $$
  VALUES
    ('worker_on',           'yes-no', 'true'::jsonb, 'the worker runs automations'),
    ('broker_identity',     'id',     'null',        'the identity connections are used as; never an operator''s'),
    ('own_hosts',           'hosts',  '[]',          'this deployment''s own serving host names; no package declares one of them'),
    ('operator_email',      'email',  'null',        'the address the first operator was named by at install'),
    ('runs_keep_days',      'days',   '2',           'days a finished run of an automation is kept (work/runs.sql)'),
    ('events_keep_days',    'days',   '2',           'days an event that came from outside is kept (work/events.sql)'),
    ('change_keep_days',    'days',   '2',           'days a day''s piece of the change stream is kept (reading/stream.sql)'),
    ('answers_keep_days',   'days',   '2',           'days the answer to a request is kept for a resend (records/receipts.sql)'),
    ('meters_keep_days',    'days',   '2',           'days a day''s counter is kept after its day (work/limits.sql)'),
    ('sessions_keep_days',  'days',   '30',          'days an idle session of an agent is kept (work/agent-sessions.sql)'),
    ('write_rules_enforce', 'classes', '[]',         'the classes of session whose declared write rules decide (access/rules.sql)')
$$;

-- Whether v is a value of the type t: null is a value of every type but yes-no and the lists.
CREATE FUNCTION core_setting_fits(t text, v jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE t
    WHEN 'yes-no' THEN jsonb_typeof(v) = 'boolean'
    WHEN 'days'   THEN v = 'null'::jsonb OR (jsonb_typeof(v) = 'number' AND v #>> '{}' ~ '^[1-9][0-9]{0,3}$')
    WHEN 'id'     THEN v = 'null'::jsonb OR (jsonb_typeof(v) = 'string' AND v #>> '{}' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
    WHEN 'email'  THEN v = 'null'::jsonb OR (jsonb_typeof(v) = 'string' AND length(v #>> '{}') <= 254
                       AND v #>> '{}' ~ '^[a-z0-9.!#$%&''*+/=?^_`{|}~-]{1,64}@[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$')
    WHEN 'hosts'  THEN jsonb_typeof(v) = 'array' AND jsonb_array_length(v) <= 16 AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(v) x
                       WHERE jsonb_typeof(x) <> 'string' OR length(x #>> '{}') > 253
                          OR x #>> '{}' !~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$')
    WHEN 'classes' THEN jsonb_typeof(v) = 'array' AND jsonb_array_length(v) <= 6
                       AND (SELECT count(DISTINCT x #>> '{}') FROM jsonb_array_elements(v) x) = jsonb_array_length(v)
                       AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(v) x WHERE jsonb_typeof(x) <> 'string'
                                          OR x #>> '{}' NOT IN ('automation', 'task', 'elevated', 'connector', 'open', 'plain'))
    ELSE false END $$;

-- every core setting: (key, value set, default). The operator's address is given to the operator alone: with no caller, or any other,
-- it reads as not set. The connections identity is an id every rule of connections reads (access/rules.sql), never an address.
CREATE FUNCTION core_settings() RETURNS TABLE (key text, value jsonb, fallback jsonb) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT d.key,
         CASE WHEN d.key <> 'operator_email' THEN s.value
              WHEN nullif(current_setting('core.caller', true), '') IS NULL THEN NULL
              WHEN public.core_is_operator(public.core_caller()) THEN s.value END,
         d.fallback
    FROM public.core_setting_defaults() d LEFT JOIN public.core_setting s ON s.key = d.key ORDER BY d.key $$;

-- One setting's value for the core's own functions, whoever calls: what the operator set, else its default. Not given to the API.
CREATE FUNCTION core_setting_value(k text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(s.value, d.fallback) FROM public.core_setting_defaults() d LEFT JOIN public.core_setting s ON s.key = d.key WHERE d.key = k $$;
REVOKE EXECUTE ON FUNCTION core_setting_value(text) FROM PUBLIC;

-- A term in days: what the operator set, else the default above. NULL when it is null: all is kept.
CREATE FUNCTION core_keep_days(k text) RETURNS int LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT (coalesce(s.value, d.fallback) #>> '{}')::int
    FROM public.core_setting_defaults() d LEFT JOIN public.core_setting s ON s.key = d.key WHERE d.key = k AND k ~ '_keep_days$' $$;
REVOKE EXECUTE ON FUNCTION core_keep_days(text) FROM PUBLIC;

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
     AND NOT coalesce(public.core_operator_member(b), false)
     AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.dst = '00000000-0000-0000-0000-000000000001' AND a.kind = 3
                        AND a.src <> '00000000-0000-0000-0000-000000000001' AND (a.until IS NULL OR a.until > now())
                        AND (a.src = b OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = b AND c.kind = 1 AND c.anc = a.src))) $$;

-- The broker may hold no operator right, and write_rules_enforce takes a fenced class only while the lifts it needs are declared:
-- enforcing it otherwise would drop those lifts. While the operators have their group, no session changes write_rules_enforce.
CREATE FUNCTION core_setting_set(k text, v jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record;
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'only the operator changes a core setting' USING ERRCODE = '42501';
  END IF;
  SELECT * INTO d FROM public.core_setting_defaults() x WHERE x.key = k;
  IF NOT FOUND THEN RAISE EXCEPTION 'no core setting %', k USING ERRCODE = '22023'; END IF;
  IF NOT public.core_setting_fits(d.type, v) THEN
    RAISE EXCEPTION '% takes a value of the type %', k, d.type USING ERRCODE = '22023';
  END IF;
  IF k = 'broker_identity' AND v <> 'null'::jsonb AND NOT public.core_broker_ok((v #>> '{}')::uuid) THEN
    RAISE EXCEPTION 'the broker is never the operator, nor a member of the operator''s group or of a group that administers "all"'
      USING ERRCODE = '22023';
  END IF;
  IF k = 'write_rules_enforce' THEN
    IF v ? 'open' AND NOT public.core_write_has_lift('open', 2, NULL) THEN
      RAISE EXCEPTION 'open is enforced only once its see lift rows are landed' USING ERRCODE = '22023';
    END IF;
    IF v ? 'connector' AND NOT (public.core_write_has_lift('connector', 2, NULL) AND public.core_write_has_lift('connector', 5, NULL)) THEN
      RAISE EXCEPTION 'connector is enforced only once its see and filing lift rows are landed' USING ERRCODE = '22023';
    END IF;
    IF public.core_operator_group() IS NOT NULL THEN
      RAISE EXCEPTION 'write_rules_enforce is changed by whoever runs the database, not by a session' USING ERRCODE = '42501';
    END IF;
  END IF;
  INSERT INTO public.core_setting (key, value) VALUES (k, v) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_setting_defaults(), core_setting_fits(text, jsonb), core_settings(), core_setting_get(text), core_broker_ok(uuid), core_setting_set(text, jsonb)
 TO core_app;
