-- What         names lead to records through a table of their own, node_key, so finding a record by its name reads no history
-- Rows         node_key is new and empty; the fill writes its rows from the key records, in batches beside the work. No row of node, link or
--              fact is written, changed or deleted. Until the fill is done every lookup also reads the key records, as before
-- Access       nobody sees more or less. node_key has no policy and no grant to the application; the functions that read it ask the same
--              rights as before and answer the same
-- Way back     the program of step 146, as it was: it reads the key records, which all stay. The rows of node_key are left and kept current
-- from_sql: 137e017de84ca1a3
-- compat_min: 56
-- locks_shared: fact
SET ROLE core_owner;

-- the setting fills_on, off as shipped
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
-- every fill asks core_fill_may first; the new tables' fills are held by fills_on, off as shipped (records/fill-may.sql)
CREATE FUNCTION core_fills_on() RETURNS boolean LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN   -- a value set wins over the default (operating/settings.sql, made after this file)
  RETURN coalesce((SELECT s.value FROM public.core_setting s WHERE s.key = 'fills_on'),
                  (SELECT d.fallback FROM public.core_setting_defaults() d WHERE d.key = 'fills_on')) = 'true'::jsonb;
END$$;
CREATE FUNCTION core_lists_fill_on() RETURNS boolean LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN   -- the lists' own stop: fills_on does not hold their fill
  RETURN coalesce((SELECT s.value FROM public.core_setting s WHERE s.key = 'lists_fill_on'),
                  (SELECT d.fallback FROM public.core_setting_defaults() d WHERE d.key = 'lists_fill_on')) = 'true'::jsonb;
END$$;
CREATE FUNCTION core_fill_may(held boolean DEFAULT true) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT NOT held OR public.core_fills_on() $$;

CREATE TABLE node_key (
  space uuid NOT NULL,
  key   text COLLATE "C" NOT NULL,
  own   boolean NOT NULL,
  node  uuid NOT NULL,
  how   smallint NOT NULL CHECK (how BETWEEN 1 AND 3),
  by    uuid NOT NULL,
  at    timestamptz NOT NULL,
  tx    xid8 NOT NULL
);
REVOKE ALL ON node_key FROM PUBLIC;
CREATE INDEX node_key_at ON node_key (key, space);
CREATE UNIQUE INDEX node_key_alias ON node_key (space, key) WHERE how = 3;
CREATE UNIQUE INDEX node_key_name ON node_key (node) WHERE how < 3;

CREATE OR REPLACE FUNCTION core_names_filled() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'node_key_filled') $$;

CREATE OR REPLACE FUNCTION core_key_row(f public.fact) RETURNS SETOF public.node_key LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((f.body->>'space')::uuid, f.by), f.body->>'key', NOT f.body ? 'space', f.node,
         (CASE f.body->>'op' WHEN 'node.create' THEN 1 WHEN 'node.key' THEN 2 ELSE 3 END)::smallint, f.by, f.at, f.tx
   WHERE f.source = 'core' AND f.body ? 'key' AND f.body->>'op' IN ('node.create', 'node.key', 'key.alias') $$;

CREATE OR REPLACE FUNCTION node_key_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    INSERT INTO public.node_key SELECT r.* FROM public.core_key_row(NEW) r ON CONFLICT DO NOTHING;
  ELSE
    DELETE FROM public.node_key k USING public.core_key_row(OLD) r
     WHERE k.space = r.space AND k.key = r.key AND k.node = r.node AND k.how = r.how;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_key_alias_at(s uuid, k text, o boolean) RETURNS uuid LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(
    (SELECT x.node FROM public.node_key x WHERE x.space = s AND x.key = k AND x.how = 3 AND x.own = o),
    (SELECT f.node FROM public.fact f WHERE NOT public.core_names_filled() AND f.source = 'core' AND f.body->>'op' = 'key.alias'
        AND coalesce(f.body->>'space', f.by::text) = s::text AND (f.body ? 'space') <> o AND f.body->>'key' = k)) $$;

CREATE OR REPLACE FUNCTION core_key_name_of(n uuid) RETURNS TABLE (key text, space uuid, own boolean) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT * FROM (SELECT x.key, x.space, x.own FROM public.node_key x WHERE x.node = n AND x.how < 3) a
  UNION ALL
  (SELECT r.key, r.space, r.own FROM public.fact f CROSS JOIN LATERAL public.core_key_row(f) r
    WHERE NOT public.core_names_filled() AND f.node = n AND f.source = 'core' AND f.body->>'op' IN ('node.create', 'node.key')
    ORDER BY f.id LIMIT 1)
  LIMIT 1 $$;

CREATE OR REPLACE FUNCTION core_node_key(key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE tm boolean := current_setting('core.timing', true) = 'on'; t0 timestamptz := clock_timestamp();   -- its steps timed
        me uuid := public.core_caller(); k uuid := public.core_key_id(key); r uuid; a uuid;
BEGIN
  a := public.core_key_alias_at(me, key, true);              -- an alias in the caller's own space answers first
  IF tm THEN PERFORM public.core_timing_add('core_node_key.alias', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  IF a IS NOT NULL THEN id := a; created := false; RETURN NEXT; RETURN; END IF;
  PERFORM set_config('core.key', jsonb_build_object('key', key)::text, true);    -- node_rec checks it against the new id
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  IF tm THEN PERFORM public.core_timing_add('core_node_key.insert', extract(epoch FROM clock_timestamp() - t0) * 1000); END IF;
  PERFORM set_config('core.key', '', true);
  id := k; created := r IS NOT NULL; RETURN NEXT;
END$$;

CREATE OR REPLACE FUNCTION core_node_space_key(space uuid, key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid; r uuid; a uuid; may public.core_answer := public.core_may('make', NULL, space, 0);
BEGIN
  IF NOT may.allowed THEN RAISE EXCEPTION '%', may.reason USING ERRCODE = '42501'; END IF;
  a := public.core_key_alias_at(space, key, false);          -- an alias in this key space answers first
  IF a IS NOT NULL THEN id := a; created := false; RETURN NEXT; RETURN; END IF;
  k := public.core_space_key_id(space, key);
  PERFORM set_config('core.key', jsonb_build_object('key', key, 'space', space)::text, true);
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  PERFORM set_config('core.key', '', true);
  IF r IS NOT NULL THEN
    INSERT INTO public.link (src, dst, kind) VALUES (space, k, 3);   -- the group has change; by = the caller, the creator
    PERFORM set_config('core.key_made', k::text, true);                 -- link_sweep: nothing to sweep for this one (access/lost-rights.sql)
    DELETE FROM public.link l WHERE l.src = me AND l.dst = k AND l.kind = 3;   -- and the maker's own change goes: it edits
                                                                        -- through the group, so leaving the group stops it
    PERFORM set_config('core.key_made', '', true);
  END IF;
  id := k; created := r IS NOT NULL; RETURN NEXT;
END$$;

CREATE OR REPLACE FUNCTION core_key_at(s uuid, key text, own boolean) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT c.x FROM (
    SELECT 1 AS o, public.core_key_alias_at(s, key, own) AS x
    UNION ALL
    SELECT 2, CASE WHEN own THEN public.core_key_id_of(s, key) ELSE public.core_space_key_id(s, key) END) c
  WHERE c.x IS NOT NULL AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = c.x) AND public.core_may_see(c.x)
  ORDER BY c.o LIMIT 1
$$;

CREATE OR REPLACE FUNCTION core_key_learn(key text, space uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid;
BEGIN
  IF space IS NOT NULL AND NOT public.core_in_group(me, space) THEN RETURN false; END IF;
  k := CASE WHEN space IS NULL THEN public.core_key_id_of(me, key) ELSE public.core_space_key_id(space, key) END;
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = k) OR NOT public.core_may_see(k)
     OR EXISTS (SELECT 1 FROM public.core_key_name_of(k)) THEN
    RETURN false;
  END IF;
  PERFORM public.core_key_rec(k, 'node.key', key, space);
  RETURN true;
END$$;

CREATE OR REPLACE FUNCTION core_node_key_of(n uuid, OUT key text, OUT space uuid, OUT own uuid) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.key, CASE WHEN NOT x.own THEN x.space END, CASE WHEN x.own THEN x.space END FROM public.core_key_name_of(n) x
$$;

CREATE OR REPLACE FUNCTION core_node_key_rebuilt() RETURNS SETOF public.node_key LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  (SELECT DISTINCT ON (r.node) r.* FROM public.fact f CROSS JOIN LATERAL public.core_key_row(f) r
    WHERE f.source = 'core' AND f.body->>'op' IN ('node.create', 'node.key') ORDER BY r.node, f.id)
  UNION ALL
  SELECT r.* FROM public.fact f CROSS JOIN LATERAL public.core_key_row(f) r WHERE f.source = 'core' AND f.body->>'op' = 'key.alias'
$$;

CREATE OR REPLACE FUNCTION core_node_key_diff() RETURNS TABLE (node uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.node, k.node),
         CASE WHEN k.node IS NULL THEN 'missing' WHEN r.node IS NULL THEN 'no such record' ELSE 'differs' END
    FROM public.core_node_key_rebuilt() r
    FULL JOIN public.node_key k ON (k.node, k.how, k.space, k.key) = (r.node, r.how, r.space, r.key)
   WHERE (k.node, k.how, k.space, k.key, k.own, k.by, k.at, k.tx) IS DISTINCT FROM (r.node, r.how, r.space, r.key, r.own, r.by, r.at, r.tx)
$$;

CREATE OR REPLACE FUNCTION core_node_key_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_node_key_diff() d WHERE d.what <> 'missing' OR public.core_names_filled() $$;

CREATE OR REPLACE FUNCTION core_node_key_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  LOCK TABLE public.fact IN SHARE ROW EXCLUSIVE MODE;   -- reads go on, writes wait
  CREATE TEMP TABLE core_node_key_rb ON COMMIT DROP AS SELECT DISTINCT d.node FROM public.core_node_key_diff() d;
  DELETE FROM public.node_key k USING pg_temp.core_node_key_rb d WHERE k.node = d.node;
  INSERT INTO public.node_key SELECT r.* FROM public.core_node_key_rebuilt() r WHERE r.node IN (SELECT d.node FROM pg_temp.core_node_key_rb d);
  SELECT count(*) INTO c FROM pg_temp.core_node_key_rb;
  DROP TABLE pg_temp.core_node_key_rb;
  RETURN c;
END$$;

CREATE OR REPLACE FUNCTION core_names_fill_start() RETURNS void LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  UPDATE public.core_setting SET value = value - 'stop' WHERE key = 'node_key_fill' $$;

CREATE OR REPLACE FUNCTION core_names_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; i bigint; cur jsonb; ln uuid; li bigint;
BEGIN
  IF NOT public.core_fill_may() THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  IF public.core_names_filled() THEN RETURN 0; END IF;
  INSERT INTO public.core_setting (key, value) VALUES ('node_key_fill', '{}') ON CONFLICT (key) DO NOTHING;   -- the first call begins it
  SELECT s.value INTO cur FROM public.core_setting s WHERE s.key = 'node_key_fill' FOR UPDATE;   -- one call at a time; a stop waits for it
  IF NOT FOUND OR cur->>'stop' = 'true' THEN RETURN 0; END IF;
  ln := coalesce((cur->>'node')::uuid, '00000000-0000-0000-0000-000000000000'); li := coalesce((cur->>'id')::bigint, -1);
  LOOP
    WITH slab AS (SELECT f.node, f.id FROM public.fact f WHERE (f.node, f.id) > (ln, li) ORDER BY f.node, f.id LIMIT 5000),
         held AS (SELECT f AS rec, f.node, f.id FROM public.fact f WHERE (f.node, f.id) IN (SELECT s.node, s.id FROM slab s)
                     AND f.source = 'core' AND f.body ? 'key' FOR SHARE),
         made AS (INSERT INTO public.node_key SELECT r.* FROM (SELECT * FROM held ORDER BY node, id) h CROSS JOIN LATERAL public.core_key_row(h.rec) r
                    ON CONFLICT DO NOTHING RETURNING 1)
    SELECT (SELECT count(*) FROM made), l.node, l.id INTO i, ln, li FROM (SELECT s.node, s.id FROM slab s ORDER BY s.node DESC, s.id DESC LIMIT 1) l;
    IF ln IS NULL THEN   -- nothing left
      DELETE FROM public.core_setting WHERE key = 'node_key_fill';
      INSERT INTO public.core_setting (key, value) VALUES ('node_key_filled', 'true') ON CONFLICT (key) DO NOTHING;
      RETURN c;
    END IF;
    c := c + i;
    UPDATE public.core_setting SET value = jsonb_build_object('node', ln, 'id', li) WHERE key = 'node_key_fill';
    IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION core_search_drain(lim int, ms int) RETURNS TABLE (nodes uuid[], queued bigint, oldest_s numeric) LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); tm boolean := current_setting('core.timing', true) = 'on'; t1 timestamptz;
        mt numeric := 0; mi numeric := 0; pk uuid[]; pn uuid[]; r record; k uuid; ts text[]; got uuid[] := '{}';
BEGIN
  IF coalesce(lim, 0) >= 1 AND pg_try_advisory_xact_lock(20261205, 98) THEN
    IF NOT EXISTS (SELECT 1 FROM public.search_drain_at d WHERE d.at > now() - interval '5 seconds') THEN
      INSERT INTO public.search_drain_at (one, at) VALUES (true, now()) ON CONFLICT (one) DO UPDATE SET at = excluded.at;
    END IF;
    SELECT array_agg(q.key), array_agg(q.node) INTO pk, pn
      FROM (SELECT p.key, p.node FROM public.search_pending p ORDER BY p.at LIMIT lim) q
     WHERE pg_try_advisory_xact_lock(20261122, (hashtext(q.key::text || ':' || q.node::text) & 255));
    IF pk IS NOT NULL THEN
      <<nodes>>
      FOR r IN SELECT n.id, n.seq, n.body, n.by FROM public.node n WHERE n.id = ANY (pn) ORDER BY n.id FOR SHARE SKIP LOCKED LOOP
        t1 := clock_timestamp(); ts := public.core_kept_terms(r.body, r."by"); mt := mt + extract(epoch FROM clock_timestamp() - t1) * 1000;
        FOR k IN SELECT u.k FROM unnest(pk, pn) u(k, n) WHERE u.n = r.id LOOP
          t1 := clock_timestamp();
          DELETE FROM public.search_pending p WHERE p.key = k AND p.node = r.id;
          IF FOUND THEN
            got := got || r.id;
            IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = k AND a.dst = r.id AND a.kind BETWEEN 2 AND 3)
               OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.id AND c.kind = 5 AND c.anc = k) THEN
              INSERT INTO public.search_idx (key, term, seq, node) SELECT k, t, r.seq, r.id FROM unnest(ts) t
                ON CONFLICT (key, term, node) DO NOTHING;
            END IF;
          END IF;
          mi := mi + extract(epoch FROM clock_timestamp() - t1) * 1000;
          EXIT nodes WHEN clock_timestamp() - t0 > greatest(coalesce(ms, 0), 0) * interval '1 millisecond';
        END LOOP;
      END LOOP;
      IF clock_timestamp() - t0 <= greatest(coalesce(ms, 0), 0) * interval '1 millisecond' THEN
        DELETE FROM public.search_pending p USING unnest(pk, pn) u(k, n)
         WHERE p.key = u.k AND p.node = u.n AND NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = u.n);
      END IF;
    END IF;
    IF pk IS NOT NULL THEN PERFORM public.core_statistics(); END IF;
    PERFORM public.core_head_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_order_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_consent_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_names_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    IF tm THEN
      PERFORM public.core_timing_add('core_search_drain.terms', mt);
      PERFORM public.core_timing_add('core_search_drain.insert', mi);
    END IF;
  END IF;
  RETURN QUERY SELECT ARRAY(SELECT DISTINCT u FROM unnest(got) u),
                      (SELECT count(*) FROM (SELECT 1 FROM public.search_pending LIMIT 10000) c),
                      (SELECT round(extract(epoch FROM now() - p.at)::numeric, 1) FROM public.search_pending p ORDER BY p.at LIMIT 1);
END$$;

CREATE TRIGGER node_key_made AFTER INSERT ON fact FOR EACH ROW WHEN (NEW.source = 'core' AND NEW.body ? 'key') EXECUTE FUNCTION node_key_keep();
CREATE TRIGGER node_key_gone AFTER DELETE ON fact FOR EACH ROW WHEN (OLD.source = 'core' AND OLD.body ? 'key') EXECUTE FUNCTION node_key_keep();
