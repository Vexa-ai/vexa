-- What         when each record was last used, as a day in node_now.used_on: kept by edits and statements in their own transaction,
--              by openings through core_used (only records the caller may see), and filled for the rows already there by
--              core_used_fill_more; the stale mark for kinds whose Type states stale_days (core_stale_mark, the worker's) and the
--              operator's list of them (core_stale_of); the setting life_used, off, which all three ask. node_now's check reads a
--              stale record as live and its repair keeps it stale; the life report counts stale records in a column of their own
-- Rows         none written by the step; the fill writes used_on of node_now and its cursor in core_setting. node, link and fact
--              are not rewritten
-- Access       nobody gains or loses a right to a record: no table is new, node_now keeps no policy and no right for the application;
--              core_used counts only records its caller may see and returns a count; core_stale_mark is the worker's and
--              core_stale_of the operator's (ids and days); who used a record is kept nowhere
-- Way back     steps/161.undo.sql: every stale record live again, the triggers and functions dropped, the functions this step
--              replaced as step 160 left them, the fill's rows of core_setting taken out; the days written stay in a column nothing reads
-- from_sql: 5f893f4dee2dabc3
-- compat_min: 56
-- locks_shared: node fact node_now
SET ROLE core_owner;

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
    ('lists_fill_on', 'true'::jsonb),
    ('life_used', 'false'::jsonb) $$;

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
  ELSIF k = 'life_used' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'life_used is true or false' USING ERRCODE = '22023'; END IF;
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

CREATE OR REPLACE FUNCTION core_used_last(n uuid) RETURNS date LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.at::date FROM public.node x WHERE x.id = n $$;

CREATE OR REPLACE FUNCTION core_used_rebuilt(ids uuid[] DEFAULT NULL) RETURNS TABLE (node uuid, used_on date) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT u.node, public.core_used_last(u.node)
    FROM (SELECT unnest(ids) AS node WHERE ids IS NOT NULL UNION ALL SELECT w.node FROM public.node_now w WHERE ids IS NULL) u
$$;

CREATE OR REPLACE FUNCTION core_used_on() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT s.value = 'true' FROM public.core_setting s WHERE s.key = 'life_used'), false) $$;

CREATE OR REPLACE FUNCTION core_used_mark(ids uuid[]) RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH due AS (SELECT w.node FROM public.node_now w WHERE w.node = ANY (ids) AND (w.used_on IS NULL OR w.used_on < current_date)
                ORDER BY w.node FOR UPDATE),
       done AS (UPDATE public.node_now w SET used_on = current_date, state = CASE WHEN w.state = 2 THEN 1 ELSE w.state END,
                       state_at = CASE WHEN w.state = 2 THEN now() ELSE w.state_at END
                  FROM due WHERE w.node = due.node RETURNING 1)
  SELECT count(*) FROM done $$;

CREATE OR REPLACE FUNCTION core_used(ids uuid[]) RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_used_mark(public.core_may_see_any(ids)) $$;

CREATE OR REPLACE FUNCTION node_used_first() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.used_on IS NULL THEN NEW.used_on := public.core_used_last(NEW.node); END IF;
  RETURN NEW;
END$$;

CREATE OR REPLACE FUNCTION node_used_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_TABLE_NAME = 'node' THEN PERFORM public.core_used_mark(ARRAY[NEW.id]);   -- a field is read only on the branch taken
  ELSE PERFORM public.core_used_mark(ARRAY[NEW.node]);
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_stale_terms() RETURNS TABLE (kind text, days int) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.kname, max((l.spec->'terms'->>'stale_days')::int)
    FROM public.landed_kind l
   WHERE jsonb_typeof(l.spec->'terms'->'stale_days') = 'number' AND (l.spec->'terms'->>'stale_days') ~ '^[0-9]{1,5}$'
   GROUP BY 1
$$;

CREATE OR REPLACE FUNCTION core_stale_mark(n int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t record; c bigint := 0; i bigint;
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() THEN RAISE EXCEPTION 'the stale mark is the worker''s' USING ERRCODE = '42501'; END IF;
  IF NOT public.core_used_on() THEN RETURN 0; END IF;
  FOR t IN SELECT * FROM public.core_stale_terms() ORDER BY 1 LOOP
    EXIT WHEN c >= n;
    WITH due AS (SELECT w.node FROM public.node_now w WHERE w.kind = t.kind AND w.state = 1 AND NOT w.pinned
                    AND w.used_on < current_date - t.days ORDER BY w.used_on, w.node LIMIT n - c FOR UPDATE SKIP LOCKED)
    UPDATE public.node_now w SET state = 2, state_at = now() FROM due WHERE w.node = due.node;
    GET DIAGNOSTICS i = ROW_COUNT;
    c := c + i;
  END LOOP;
  RETURN c;
END$$;

CREATE OR REPLACE FUNCTION core_stale_of(k text, n int, after_on date DEFAULT NULL, after uuid DEFAULT NULL)
RETURNS TABLE (node uuid, used_on date, stale_since timestamptz) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN RAISE EXCEPTION 'only the operator asks which records went stale' USING ERRCODE = '42501'; END IF;
  RETURN QUERY SELECT w.node, w.used_on, w.state_at FROM public.node_now w
   WHERE public.core_used_on() AND w.kind = k AND w.state = 2 AND NOT w.pinned
     AND (after_on IS NULL OR (w.used_on, w.node) > (after_on, after))
     AND w.node = ANY (public.core_may_see_any(ARRAY[w.node]))
   ORDER BY w.used_on, w.node LIMIT least(greatest(n, 0), 1000);
END$$;

CREATE OR REPLACE FUNCTION core_used_filled() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'used_on_filled') $$;

CREATE OR REPLACE FUNCTION core_used_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; after uuid; ids uuid[];
BEGIN
  IF NOT public.core_fill_may() THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  IF NOT public.core_now_filled() THEN RETURN 0; END IF;   -- it walks node_now: until record state is filled it would end too soon
  IF public.core_used_filled() OR NOT pg_try_advisory_xact_lock(hashtext('used_on_fill')) THEN RETURN 0; END IF;
  SELECT (s.value->>'after')::uuid INTO after FROM public.core_setting s WHERE s.key = 'used_on_fill';
  LOOP
    ids := ARRAY(SELECT w.node FROM public.node_now w WHERE after IS NULL OR w.node > after ORDER BY w.node LIMIT 1000);
    IF cardinality(ids) = 0 THEN
      DELETE FROM public.core_setting WHERE key = 'used_on_fill';
      INSERT INTO public.core_setting (key, value) VALUES ('used_on_filled', 'true') ON CONFLICT (key) DO NOTHING;
      RETURN c;
    END IF;
    WITH due AS (SELECT w.node FROM public.node_now w WHERE w.node = ANY (ids) ORDER BY w.node FOR UPDATE)
    UPDATE public.node_now w SET used_on = r.used_on FROM due, public.core_used_rebuilt(ids) r
     WHERE w.node = due.node AND r.node = due.node AND (w.used_on IS NULL OR w.used_on < r.used_on);
    after := ids[cardinality(ids)]; c := c + cardinality(ids);
    INSERT INTO public.core_setting (key, value) VALUES ('used_on_fill', jsonb_build_object('after', after))
      ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
    IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION core_used_diff() RETURNS TABLE (node uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT w.node, CASE WHEN w.used_on IS NULL THEN 'missing' WHEN w.used_on > current_date THEN 'ahead' ELSE 'behind' END
    FROM public.node_now w JOIN public.core_used_rebuilt() r ON r.node = w.node
   WHERE w.used_on < r.used_on OR w.used_on > current_date OR (w.used_on IS NULL AND public.core_used_filled())
$$;

CREATE OR REPLACE FUNCTION core_used_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_used_diff() $$;

CREATE OR REPLACE FUNCTION core_used_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE ids uuid[] := ARRAY(SELECT d.node FROM public.core_used_diff() d ORDER BY 1);
BEGIN
  WITH due AS (SELECT w.node FROM public.node_now w WHERE w.node = ANY (ids) ORDER BY w.node FOR UPDATE)
  UPDATE public.node_now w SET used_on = CASE WHEN w.used_on > current_date THEN r.used_on ELSE greatest(w.used_on, r.used_on) END
    FROM due, public.core_used_rebuilt(ids) r WHERE w.node = due.node AND r.node = due.node;
  RETURN cardinality(ids);
END$$;

CREATE OR REPLACE FUNCTION core_node_now_diff() RETURNS TABLE (node uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.node, w.node), CASE WHEN w.node IS NULL THEN 'missing' WHEN r.node IS NULL THEN 'no such record' ELSE 'differs' END
    FROM public.core_node_now_rebuilt() r FULL JOIN public.node_now w ON w.node = r.node
   WHERE (w.node, w.kind, CASE WHEN w.state = 2 THEN 1 ELSE w.state END, CASE WHEN w.state = 4 THEN w.state_at END, w.first_by, w.edits, w.was_permission)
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
    ON CONFLICT (node) DO UPDATE SET kind = EXCLUDED.kind,
                                     state = CASE WHEN w.state = 2 AND EXCLUDED.state = 1 THEN 2 ELSE EXCLUDED.state END,
                                     state_at = CASE WHEN w.state = 2 AND EXCLUDED.state = 1 THEN w.state_at ELSE EXCLUDED.state_at END, first_by = EXCLUDED.first_by,
                                     edits = EXCLUDED.edits, was_permission = EXCLUDED.was_permission;
  DELETE FROM public.node_hand h WHERE h.node = ANY (ids);
  INSERT INTO public.node_hand SELECT r.* FROM public.core_node_hand_rebuilt(ids) r WHERE EXISTS (SELECT 1 FROM public.node x WHERE x.id = r.node);
  c := cardinality(ids);
  RETURN c;
END$$;
DROP FUNCTION core_report.life_report();
CREATE OR REPLACE FUNCTION core_report.life_report() RETURNS TABLE (kind text, live bigint, ended bigint, made_7d bigint, exact boolean, stale bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.kind, sum(x.n) FILTER (WHERE x.state = 1)::bigint, sum(x.n) FILTER (WHERE x.state = 4)::bigint,
         sum(x.made)::bigint, public.core_life_exact(), sum(x.n) FILTER (WHERE x.state = 2)::bigint
    FROM (SELECT c.kind, c.state, c.n, 0 AS made FROM public.life_count c
          UNION ALL SELECT d.kind, d.state, d.d, CASE WHEN d.day > current_date - 7 THEN d.made ELSE 0 END FROM public.life_delta d
           WHERE d.id > coalesce((SELECT (s.value->>'upto')::bigint FROM public.core_setting s WHERE s.key = 'life_count_folded'), 0)
              OR d.tx >= (SELECT (s.value->>'xmin')::xid8 FROM public.core_setting s WHERE s.key = 'life_count_folded')
          UNION ALL SELECT y.kind, 0, 0, y.made FROM public.life_day y WHERE y.day > current_date - 7) x
   GROUP BY 1 ORDER BY 1
$$;
REVOKE ALL ON FUNCTION core_report.life_report() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_report.life_report() TO core_verify;

CREATE TRIGGER node_used_first BEFORE INSERT ON node_now FOR EACH ROW EXECUTE FUNCTION node_used_first();
CREATE TRIGGER node_used_edit AFTER UPDATE ON node FOR EACH ROW WHEN (NEW.at IS DISTINCT FROM OLD.at) EXECUTE FUNCTION node_used_keep();
CREATE TRIGGER fact_used AFTER INSERT ON fact FOR EACH ROW
  WHEN (left(NEW.source, 4) <> 'core' AND left(NEW.source, 7) <> 'broker:' AND NEW.source NOT IN ('queue', 'erase'))
  EXECUTE FUNCTION node_used_keep();

GRANT EXECUTE ON FUNCTION core_used(uuid[]), core_used_fill_more(numeric), core_stale_mark(int),
  core_stale_of(text, int, date, uuid) TO core_app;
