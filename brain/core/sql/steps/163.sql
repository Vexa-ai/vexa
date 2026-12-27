-- What         ties whose lower end has nothing under it share their kind's lock
-- Rows         none: only functions and two triggers change. node, link, fact and closure are not rewritten
-- Access       nobody sees or changes anything they could not before: only which locks a write takes, and in which order, changes
-- Way back     a step of its own, written beside this line and not in it: the seven functions as step 162 left them, and the new
--              trigger function made to do nothing
-- from_sql: 27b5d9375aea6262
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_tie_lock(k smallint, low uuid, high uuid, adds boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g text := CASE k WHEN 1 THEN 'core.member' ELSE 'core.filing' END; kl int := CASE k WHEN 1 THEN 7001 ELSE 7005 END;
        m text := coalesce(current_setting(g, true), ''); n int := coalesce(nullif(current_setting(g || '_ties', true), ''), '0')::int; own boolean := false;
BEGIN
  -- The setting is a hint anybody may write, so each claim is checked against the lock itself: a try on a lock this transaction holds
  -- alone answers at once from its own memory, and the shared lock is taken again, which costs as little.
  IF m = 'alone' THEN
    IF pg_try_advisory_xact_lock(kl) THEN RETURN; END IF;
    m := '';
  END IF;
  IF adds AND high IS NULL THEN                   -- the tie's own trigger names its upper end and takes the keys
    PERFORM pg_advisory_xact_lock_shared(kl); IF m = '' THEN PERFORM set_config(g, 'shared', true); END IF;
    RETURN;
  END IF;
  IF adds AND k = 5 THEN                          -- the record's own row first: only a row this transaction wrote can be a record made here
    own := EXISTS (SELECT 1 FROM public.node n WHERE n.id = low AND n.xmin::text::bigint = pg_current_xact_id()::text::bigint % 4294967296)
           AND public.core_made_here(low);
  END IF;
  IF adds AND (own OR n < 256) THEN
    PERFORM pg_advisory_xact_lock_shared(kl); IF m = '' THEN m := 'shared'; PERFORM set_config(g, m, true); END IF;
    IF own THEN PERFORM pg_advisory_xact_lock_shared(kl, hashtext(high::text)); RETURN; END IF;
    -- the two keys in one order, so that two ties of the same two records the other way round wait and do not deadlock
    IF hashtext(low::text) <= hashtext(high::text) THEN
      PERFORM pg_advisory_xact_lock(kl, hashtext(low::text)); PERFORM pg_advisory_xact_lock_shared(kl, hashtext(high::text));
    ELSE
      PERFORM pg_advisory_xact_lock_shared(kl, hashtext(high::text)); PERFORM pg_advisory_xact_lock(kl, hashtext(low::text));
    END IF;
    PERFORM set_config(g || '_ties', (n + 1)::text, true);
    IF NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = low AND c.kind = k) THEN RETURN; END IF;
  END IF;
  IF m = '' THEN PERFORM pg_advisory_xact_lock(kl);
  ELSE
    FOR i IN 1..5 LOOP                            -- a write that has just ended may still be letting go of its share: a few short tries
      EXIT WHEN pg_try_advisory_xact_lock(kl);
      IF i = 5 THEN
        RAISE EXCEPTION 'this write needs the lock of every % link alone, and another write shares it: start again', CASE k WHEN 1 THEN 'member' ELSE '`in`' END
          USING ERRCODE = '40001';
      END IF;
      PERFORM pg_sleep(0.01);
    END LOOP;
  END IF;
  PERFORM set_config(g, 'alone', true);
END$$;

CREATE OR REPLACE FUNCTION core_filing_lock(record uuid, adds boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN PERFORM public.core_tie_lock(5::smallint, record, NULL, adds); END$$;

CREATE OR REPLACE FUNCTION link_tie_lock() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN PERFORM public.core_tie_lock(NEW.kind, NEW.src, NEW.dst, true); RETURN NEW; END IF;
  PERFORM public.core_tie_lock(OLD.kind, OLD.src, OLD.dst, false); RETURN OLD;
END$$;

CREATE OR REPLACE FUNCTION link_closure() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE s uuid; d uuid; k smallint; sgn int; maxd int; up int; dn int;
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF (NEW.src, NEW.dst, NEW.kind) IS DISTINCT FROM (OLD.src, OLD.dst, OLD.kind) THEN
      RAISE EXCEPTION 'a link''s ends and kind cannot change' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
  END IF;
  IF TG_OP = 'INSERT' THEN s := NEW.src; d := NEW.dst; k := NEW.kind; sgn := 1; ELSE s := OLD.src; d := OLD.dst; k := OLD.kind; sgn := -1; END IF;
  IF k NOT IN (1, 5) THEN RETURN NULL; END IF;
  IF sgn = 1 THEN
    IF d = '00000000-0000-0000-0000-000000000001' THEN RAISE EXCEPTION '"all" is implicit: nothing is stored in it' USING ERRCODE = '23514'; END IF;
    IF s = d OR EXISTS (SELECT 1 FROM public.closure WHERE node = d AND kind = k AND anc = s) THEN
      RAISE EXCEPTION '% cycle', CASE k WHEN 1 THEN 'member' ELSE 'in' END USING ERRCODE = '23514';
    END IF;
    IF k = 5 THEN                            -- collection depth: `in` only
      SELECT val INTO maxd FROM public.core_setting WHERE key = 'in_depth';
      IF maxd IS NOT NULL THEN
        WITH RECURSIVE u(n, h) AS (SELECT d, 0 UNION ALL SELECT l.dst, u.h + 1 FROM u JOIN public.link l ON l.src = u.n AND l.kind = 5 WHERE u.h <= maxd)
          SELECT max(h) INTO up FROM u;
        WITH RECURSIVE w(n, h) AS (SELECT s, 0 UNION ALL SELECT l.src, w.h + 1 FROM w JOIN public.link l ON l.dst = w.n AND l.kind = 5 WHERE w.h <= maxd)
          SELECT max(h) INTO dn FROM w;
        IF dn + 1 + up > maxd THEN
          RAISE EXCEPTION 'collections nest at most % deep (this link would make %)', maxd, dn + 1 + up USING ERRCODE = '23514';
        END IF;
      END IF;
    END IF;
    -- nothing is under s yet: a person joining, a record being filed. It gains d and what d is in
    IF NOT EXISTS (SELECT 1 FROM public.closure WHERE anc = s AND kind = k) THEN
      INSERT INTO public.closure AS c (node, kind, anc, paths)
        SELECT s, k, d, 1 UNION ALL SELECT s, k, y.anc, y.paths FROM public.closure y WHERE y.node = d AND y.kind = k
      ON CONFLICT (node, kind, anc) DO UPDATE SET paths = c.paths + EXCLUDED.paths;
      RETURN NULL;
    END IF;
    -- every (descendant of s, ancestor of d) pair gains the product of the path counts
    INSERT INTO public.closure AS c (node, kind, anc, paths)
      SELECT x.node, k, y.anc, sum(x.paths * y.paths)
      FROM (SELECT s AS node, 1::bigint AS paths UNION ALL SELECT node, paths FROM public.closure WHERE anc = s AND kind = k) x,
           (SELECT d AS anc,  1::bigint AS paths UNION ALL SELECT anc,  paths FROM public.closure WHERE node = d AND kind = k) y
      GROUP BY 1, 3
    ON CONFLICT (node, kind, anc) DO UPDATE SET paths = c.paths + EXCLUDED.paths;
  ELSE
    -- the same pairs lose the same product; a row that reaches zero is deleted
    WITH delta AS (
      SELECT x.node, y.anc, sum(x.paths * y.paths) AS n
      FROM (SELECT s AS node, 1::bigint AS paths UNION ALL SELECT node, paths FROM public.closure WHERE anc = s AND kind = k) x,
           (SELECT d AS anc,  1::bigint AS paths UNION ALL SELECT anc,  paths FROM public.closure WHERE node = d AND kind = k) y
      GROUP BY 1, 2),
    gone AS (DELETE FROM public.closure c USING delta WHERE c.node = delta.node AND c.kind = k AND c.anc = delta.anc AND c.paths = delta.n)
    UPDATE public.closure c SET paths = c.paths - delta.n FROM delta
      WHERE c.node = delta.node AND c.kind = k AND c.anc = delta.anc AND c.paths > delta.n;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_closure_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(7001); PERFORM pg_advisory_xact_lock(7005);
  PERFORM set_config('core.member', 'alone', true), set_config('core.filing', 'alone', true);
  DROP TABLE IF EXISTS pg_temp.core_closure_rb;
  CREATE TEMP TABLE core_closure_rb ON COMMIT DROP AS SELECT r.kind, r.node, r.anc, r.paths FROM public.core_closure_rebuilt() r;
  DELETE FROM public.closure c WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_closure_rb r WHERE r.kind = c.kind AND r.node = c.node AND r.anc = c.anc);
  GET DIAGNOSTICS a = ROW_COUNT;
  INSERT INTO public.closure AS c (node, kind, anc, paths) SELECT r.node, r.kind, r.anc, r.paths FROM pg_temp.core_closure_rb r
    ON CONFLICT (node, kind, anc) DO UPDATE SET paths = EXCLUDED.paths WHERE c.paths <> EXCLUDED.paths;
  GET DIAGNOSTICS b = ROW_COUNT;
  ANALYZE public.closure;                        -- a repaired table needs fresh statistics, or membership writes crawl
  RETURN a + b;
END$$;

CREATE OR REPLACE FUNCTION core_write_locks(links jsonb, alone boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE l record; seen uuid[]; files boolean; moves boolean; joins boolean; nests boolean; onto boolean := false;
BEGIN
  SELECT coalesce(bool_or(x.kind = 5), false), coalesce(bool_or(x.kind = 1), false),
         coalesce(bool_or((x.kind = 5 AND x.ends) OR (x.kind IN (1, 3) AND x.ends)), false),
         coalesce(bool_or(x.kind IN (1, 5) AND EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = x.src AND c.kind = x.kind)), false)
           OR count(*) FILTER (WHERE x.kind = 1) > 256 OR count(*) FILTER (WHERE x.kind = 5 AND x.src IS NOT NULL) > 256,
         public.core_may_see_any(array_agg(DISTINCT x.dst) FILTER (WHERE x.kind IN (2, 3, 5) AND x.dst IS NOT NULL))
    INTO files, joins, moves, nests, seen FROM jsonb_to_recordset(links) x(src uuid, dst uuid, kind smallint, ends boolean);
  IF joins AND (moves OR nests OR alone) THEN PERFORM pg_advisory_xact_lock(7001); PERFORM set_config('core.member', 'alone', true);
  ELSIF joins THEN PERFORM pg_advisory_xact_lock_shared(7001); PERFORM set_config('core.member', 'shared', true); END IF;
  IF moves OR (files AND (alone OR nests)) THEN PERFORM pg_advisory_xact_lock(7005); PERFORM set_config('core.filing', 'alone', true);
  ELSIF files THEN PERFORM set_config('core.filing', 'shared', true); PERFORM pg_advisory_xact_lock_shared(7005);
  ELSE
    onto := EXISTS (SELECT 1 FROM jsonb_to_recordset(links) x(dst uuid, kind smallint)   -- cgrant_keep's check, read the same way (a range: the index answers it)
                     WHERE x.kind IN (2, 3) AND EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN x.dst AND x.dst AND m.kind = 5));
    IF onto THEN PERFORM pg_advisory_xact_lock_shared(7005); END IF;
  END IF;
  -- the keys of the ties that share a lock, all now and in one order, so that two writes whose ties cross wait instead of deadlocking
  PERFORM CASE WHEN y.low THEN pg_advisory_xact_lock(y.kl, y.h) ELSE pg_advisory_xact_lock_shared(y.kl, y.h) END
     FROM (SELECT CASE x.kind WHEN 1 THEN 7001 ELSE 7005 END AS kl, hashtext(e.id::text) AS h, bool_or(e.low) AS low
             FROM jsonb_to_recordset(links) x(src uuid, dst uuid, kind smallint, ends boolean), LATERAL (VALUES (x.src, true), (x.dst, false)) e(id, low)
            WHERE x.kind IN (1, 5) AND x.ends IS NOT TRUE AND x.src IS NOT NULL AND x.dst IS NOT NULL
              AND current_setting(CASE x.kind WHEN 1 THEN 'core.member' ELSE 'core.filing' END, true) = 'shared'
            GROUP BY 1, 2 ORDER BY 1, 2) y;
  IF EXISTS (SELECT 1 FROM jsonb_to_recordset(links) x(kind smallint) WHERE x.kind = 110) THEN PERFORM pg_advisory_xact_lock(7110); END IF;
  -- each row as strongly as the triggers will lock it, so that none is made stronger later
  FOR l IN SELECT x.dst, bool_or(x.kind = 5 OR x.ends) AS strong, bool_and(x.kind = 5 AND x.ends IS NOT TRUE) AS filed
             FROM jsonb_to_recordset(links) x(dst uuid, kind smallint, ends boolean)
            WHERE x.kind IN (2, 3, 5) AND x.dst = ANY (seen) GROUP BY 1 ORDER BY 1 LOOP
    IF l.filed AND EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = l.dst AND c.kind = 5) THEN CONTINUE;
    ELSIF l.strong THEN PERFORM 1 FROM public.node WHERE id = l.dst FOR NO KEY UPDATE;
    ELSE PERFORM 1 FROM public.node WHERE id = l.dst FOR SHARE; END IF;
    -- it got its first content while this write waited for its row: 7005 is needed after all, and may not be taken after a row
    IF NOT (files OR moves OR onto) AND EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = l.dst AND c.kind = 5) THEN
      RAISE EXCEPTION 'a record this write grants on became a collection meanwhile: start again' USING ERRCODE = '40001';
    END IF;
  END LOOP;
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(x.src::text || ':' || x.dst::text) & 255) AS b FROM jsonb_to_recordset(links) x(src uuid, dst uuid, kind smallint)
            WHERE x.kind IN (2, 3) AND x.src IS NOT NULL AND x.dst = ANY (seen) ORDER BY 1) y;
END$$;

CREATE OR REPLACE FUNCTION core_kind_locks(kinds smallint[], grants uuid[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g uuid;
BEGIN
  IF 1 = ANY (kinds) THEN PERFORM pg_advisory_xact_lock(7001); PERFORM set_config('core.member', 'alone', true); END IF;
  IF 5 = ANY (kinds) THEN PERFORM pg_advisory_xact_lock(7005); PERFORM set_config('core.filing', 'alone', true);
  ELSE
    FOREACH g IN ARRAY coalesce(grants, '{}') LOOP
      IF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN g AND g AND m.kind = 5) THEN
        PERFORM pg_advisory_xact_lock_shared(7005); EXIT;
      END IF;
    END LOOP;
  END IF;
  IF 110 = ANY (kinds) THEN PERFORM pg_advisory_xact_lock(7110); END IF;
END$$;

CREATE OR REPLACE FUNCTION core_run_back(queue uuid) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; x uuid;
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() OR queue IS DISTINCT FROM public.core_key_id_of(public.core_operator(), 'worker:queue') THEN RETURN; END IF;
  PERFORM public.core_kind_locks('{5}', '{}');      -- up to 500 filings: the lock of `in` links alone first, as an install takes it
  FOR r IN SELECT * FROM public.run o WHERE o.ended IS NULL AND (o.until IS NULL OR o.until <= clock_timestamp()) ORDER BY o.seq LIMIT 500 FOR UPDATE SKIP LOCKED LOOP
    DELETE FROM public.run o WHERE o.id = r.id;
    SELECT k.id INTO x FROM public.core_node_key('work:' || r.automation::text || '/' || (r.body->>'trigger'), r.body::text) k;
    IF x IS DISTINCT FROM r.id THEN RAISE EXCEPTION 'the run % has another id as a record: %', r.id, x; END IF;
    INSERT INTO public.link (src, dst, kind) VALUES (x, queue, 5) ON CONFLICT DO NOTHING;
    INSERT INTO public.queue_open (queue, item) SELECT core_run_back.queue, x WHERE NOT public.core_item_done(x) ON CONFLICT DO NOTHING;   -- filed before
  END LOOP;
END$$;

CREATE TRIGGER a_tie_lock_i BEFORE INSERT ON link FOR EACH ROW WHEN (NEW.kind IN (1, 5)) EXECUTE FUNCTION link_tie_lock();
CREATE TRIGGER a_tie_lock_d BEFORE DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (1, 5)) EXECUTE FUNCTION link_tie_lock();
