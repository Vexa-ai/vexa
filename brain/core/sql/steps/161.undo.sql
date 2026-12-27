-- The way back of step 161: every stale record live again first, so that nothing is left in a state the step before does not know;
-- then the triggers and functions of records/used.sql dropped, the fill's rows of core_setting and the setting life_used taken out,
-- and the functions the step replaced (the two of the settings, node_now's check and repair, the life report) as step 160 left them.
-- The days the step's writers put in node_now.used_on stay: nothing reads that column without these functions.
SET ROLE core_owner;

UPDATE node_now SET state = 1, state_at = now() WHERE state = 2;
DROP TRIGGER node_used_first ON node_now;
DROP TRIGGER node_used_edit ON node;
DROP TRIGGER fact_used ON fact;
DROP FUNCTION node_used_first();
DROP FUNCTION node_used_keep();
DROP FUNCTION core_used(uuid[]);
DROP FUNCTION core_used_mark(uuid[]);
DROP FUNCTION core_stale_mark(int);
DROP FUNCTION core_stale_of(text, int, date, uuid);
DROP FUNCTION core_stale_terms();
DROP FUNCTION core_used_repair();
DROP FUNCTION core_used_check();
DROP FUNCTION core_used_diff();
DROP FUNCTION core_used_fill_more(numeric);
DROP FUNCTION core_used_filled();
DROP FUNCTION core_used_on();
DROP FUNCTION core_used_rebuilt(uuid[]);
DROP FUNCTION core_used_last(uuid);
DELETE FROM core_setting WHERE key IN ('used_on_fill', 'used_on_filled', 'life_used');

CREATE OR REPLACE FUNCTION core_setting_defaults() RETURNS TABLE (key text, fallback jsonb) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  VALUES
    ('worker_on', 'true'::jsonb),
    ('broker_identity', 'null'::jsonb),
    ('own_hosts', '[]'::jsonb),
    ('operator_email', 'null'::jsonb),
    ('runs_keep_days', 'null'::jsonb),
    ('answers_keep_days', 'null'::jsonb),
    ('meters_keep_days', 'null'::jsonb),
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

CREATE OR REPLACE FUNCTION core_node_now_diff() RETURNS TABLE (node uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.node, w.node), CASE WHEN w.node IS NULL THEN 'missing' WHEN r.node IS NULL THEN 'no such record' ELSE 'differs' END
    FROM public.core_node_now_rebuilt() r FULL JOIN public.node_now w ON w.node = r.node
   WHERE (w.node, w.kind, w.state, CASE WHEN w.state = 4 THEN w.state_at END, w.first_by, w.edits, w.was_permission)
         IS DISTINCT FROM (r.node, r.kind, r.state, CASE WHEN r.state = 4 THEN r.state_at END, r.first_by, r.edits, r.was_permission)
$$;

CREATE OR REPLACE FUNCTION core_node_now_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE ids uuid[]; c bigint;
BEGIN
  LOCK TABLE public.node IN SHARE ROW EXCLUSIVE MODE;   -- reads go on, writes wait
  LOCK TABLE public.fact IN SHARE ROW EXCLUSIVE MODE;
  ids := ARRAY(SELECT d.node FROM public.core_node_now_diff() d UNION SELECT d.node FROM public.core_node_hand_diff() d);
  DELETE FROM public.node_now w WHERE w.node = ANY (ids) AND NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = w.node);
  INSERT INTO public.node_now AS w (node, kind, state, state_at, first_by, edits, was_permission)
    SELECT r.* FROM public.core_node_now_rebuilt(ids) r
    ON CONFLICT (node) DO UPDATE SET kind = EXCLUDED.kind, state = EXCLUDED.state, state_at = EXCLUDED.state_at, first_by = EXCLUDED.first_by,
                                     edits = EXCLUDED.edits, was_permission = EXCLUDED.was_permission;
  DELETE FROM public.node_hand h WHERE h.node = ANY (ids);
  INSERT INTO public.node_hand SELECT r.* FROM public.core_node_hand_rebuilt(ids) r WHERE EXISTS (SELECT 1 FROM public.node x WHERE x.id = r.node);
  c := cardinality(ids);
  RETURN c;
END$$;

DROP FUNCTION core_report.life_report();
CREATE FUNCTION core_report.life_report() RETURNS TABLE (kind text, live bigint, ended bigint, made_7d bigint, exact boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.kind, sum(x.n) FILTER (WHERE x.state = 1)::bigint, sum(x.n) FILTER (WHERE x.state = 4)::bigint,
         sum(x.made)::bigint, public.core_life_exact()
    FROM (SELECT c.kind, c.state, c.n, 0 AS made FROM public.life_count c
          UNION ALL SELECT d.kind, d.state, d.d, CASE WHEN d.day > current_date - 7 THEN d.made ELSE 0 END FROM public.life_delta d
           WHERE d.id > coalesce((SELECT (s.value->>'upto')::bigint FROM public.core_setting s WHERE s.key = 'life_count_folded'), 0)
              OR d.tx >= (SELECT (s.value->>'xmin')::xid8 FROM public.core_setting s WHERE s.key = 'life_count_folded')
          UNION ALL SELECT y.kind, 0, 0, y.made FROM public.life_day y WHERE y.day > current_date - 7) x
   GROUP BY 1 ORDER BY 1
$$;
REVOKE ALL ON FUNCTION core_report.life_report() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_report.life_report() TO core_verify;
