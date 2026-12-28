-- closure is kept by the database, exactly, for both kinds. No application code writes it.
SET ROLE core_owner;

-- ---- Who waits for whom
-- Was this record made by the transaction that asks? Then nobody else can see it, link to it or have anything filed in it.
-- Nothing is recorded about a record before the write that creates it, so the first of its facts is enough for one that was there before,
-- however many it has. Its creation is among the first few of a new one.
CREATE FUNCTION core_made_here(n uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF (SELECT f.tx FROM public.fact f WHERE f.node = n ORDER BY f.id LIMIT 1) IS DISTINCT FROM pg_current_xact_id() THEN RETURN false; END IF;
  RETURN coalesce((SELECT f.tx FROM public.fact f WHERE f.node = n AND f.source = 'core' AND f.body->>'op' = 'node.create' ORDER BY f.id LIMIT 1) = pg_current_xact_id(), false);
END$$;

-- The locks of ties: 7001 for member links, 7005 for `in` links, the kind's lock. A tie whose lower end has nothing under it (a person
-- joining, a record being filed) only adds rows of that lower end. It shares the kind's lock and takes two keys of its own under the same
-- number: its lower end's alone and its upper end's shared. So two people joining two groups, or filing two records, run beside each other,
-- and a tie under a record that is itself being tied at the same moment (an empty group nested while its first member joins) waits for it.
-- A record made in this same write needs no key of its own: nobody else can see it. Every other tie (its lower end has something under
-- it, or it is taken away) takes the kind's lock alone.
-- A write keys at most 256 ties of a kind, so that one statement of many members cannot fill the server's lock table; from the 257th on
-- it needs the lock alone. A write that shares the lock and then needs it alone takes it when nobody else shares it within about 50 ms;
-- otherwise it is refused with 40001 and starts again (core_write_locks, access/guard.sql, can ask for it alone first). Waiting there would have two such
-- writes wait for each other. The setting core.member or core.filing says what this transaction holds: '', 'shared' or 'alone'.
CREATE FUNCTION core_tie_lock(k smallint, low uuid, high uuid, adds boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g text := CASE k WHEN 1 THEN 'core.member' ELSE 'core.filing' END; kl int := CASE k WHEN 1 THEN 7001 ELSE 7005 END;
        m text := coalesce(current_setting(g, true), ''); n int; own boolean := false;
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
  -- the ties this transaction keyed of the kind, counted in a setting of its own; one that is not a count from 0 up takes the lock alone
  n := coalesce(nullif(current_setting(g || '_ties', true), ''), '0')::int;
  IF n < 0 THEN n := 256; END IF;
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

-- The same for an `in` link whose upper end the caller does not name (reading/index-collections.sql). The tie's own trigger names it.
CREATE FUNCTION core_filing_lock(record uuid, adds boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN PERFORM public.core_tie_lock(5::smallint, record, NULL, adds); END$$;

-- A tie's locks come before any other trigger of the link locks a row: two ties of the same two records then wait on the keys, in one
-- order, and the later one sees what the earlier one did (a cycle, a lower end that has something under it now). They come after
-- a_box_first (packages/places.sql), which may file the record into a place's own box instead: the key is the one of the box.
CREATE FUNCTION link_tie_lock() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN PERFORM public.core_tie_lock(NEW.kind, NEW.src, NEW.dst, true); RETURN NEW; END IF;
  PERFORM public.core_tie_lock(OLD.kind, OLD.src, OLD.dst, false); RETURN OLD;
END$$;
CREATE TRIGGER a_tie_lock_i BEFORE INSERT ON link FOR EACH ROW WHEN (NEW.kind IN (1, 5)) EXECUTE FUNCTION link_tie_lock();
CREATE TRIGGER a_tie_lock_d BEFORE DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (1, 5)) EXECUTE FUNCTION link_tie_lock();

-- One body for both kinds; each kind has its own lock (7001 member, 7005 in), so the two do not wait for each other.
-- A cycle is refused per kind. A loop that mixes the kinds is not a cycle: no walk follows both.
-- Planned for each call's own records: a generic plan of «anything under s» reads the whole closure where one ancestor holds most rows.
CREATE FUNCTION link_closure() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
SET plan_cache_mode = force_custom_plan AS $$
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
CREATE TRIGGER link_closure_iud AFTER INSERT OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION link_closure();
CREATE TRIGGER link_closure_u  BEFORE UPDATE ON link FOR EACH ROW EXECUTE FUNCTION link_closure();

-- ---- A made table: checked, and rebuilt from the links (operating/made.sql)
-- A difference means a bug or a hand edit: the report shows the check, the carry rebuilds. Never TRUNCATE: it stops every read.
--
-- How many closure rows fail the one-step rule; 0 means closure is right. It takes no lock (one statement sees link and closure at the
-- same moment) and walks no graph, so its cost does not grow with the number of parallel routes. A row is right when
--   paths(node, anc) = [node is directly linked to anc] + the sum of paths(m, anc) over every m that node is directly linked to.
-- With no cycle in the links only the true closure satisfies this for every row. It says whether closure is wrong, not where: one wrong
-- row also fails the rows computed from it.
CREATE FUNCTION core_closure_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH e AS MATERIALIZED (SELECT q.kind, q.node, q.anc, sum(q.k)::bigint AS paths FROM (
      SELECT l.kind, l.src AS node, l.dst AS anc, 1::bigint AS k FROM public.link l WHERE l.kind IN (1, 5)
      UNION ALL
      SELECT l.kind, l.src, c.anc, c.paths FROM public.link l JOIN public.closure c ON c.node = l.dst AND c.kind = l.kind WHERE l.kind IN (1, 5)) q
    GROUP BY 1, 2, 3)
  SELECT count(*) FROM public.closure c FULL JOIN e ON c.kind = e.kind AND c.node = e.node AND c.anc = e.anc WHERE c.paths IS DISTINCT FROM e.paths
$$;

-- What closure must be, from the links alone, with path counts. It follows every path once, so its cost grows with the sum of all path
-- counts: fine for groups and collections as people make them, not for a graph with millions of parallel routes.
CREATE FUNCTION core_closure_from_links() RETURNS TABLE (kind smallint, node uuid, anc uuid, paths bigint)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE up(kind, node, anc) AS (
    SELECT l.kind, l.src, l.dst FROM public.link l WHERE l.kind IN (1, 5)
    UNION ALL                                    -- every path, so the paths can be counted
    SELECT up.kind, up.node, l.dst FROM up JOIN public.link l ON l.kind = up.kind AND l.src = up.anc)
    CYCLE anc SET looped USING path              -- a path that comes back to an end it passed stops there: a broken store still ends
  SELECT up.kind, up.node, up.anc, count(*)::bigint FROM up WHERE NOT up.looped GROUP BY 1, 2, 3
$$;

-- Makes closure again from the links alone, changing only the rows that differ. Returns how many rows it changed. It takes both kinds' locks alone
-- first (7001 member, 7005 in): member and in writes wait for it; reads never do.
CREATE FUNCTION core_closure_rebuild() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp SET lock_timeout = '10s' AS $$
DECLARE a bigint; b bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(7001); PERFORM pg_advisory_xact_lock(7005);
  PERFORM set_config('core.member', 'alone', true), set_config('core.filing', 'alone', true);
  -- what follows closure (sort keys, search documents) is made by its own rebuild after this one (core_made_rebuild), not row by row here
  ALTER TABLE public.closure DISABLE TRIGGER USER;
  DROP TABLE IF EXISTS pg_temp.core_closure_rb;
  CREATE TEMP TABLE core_closure_rb ON COMMIT DROP AS SELECT r.kind, r.node, r.anc, r.paths FROM public.core_closure_from_links() r;
  DELETE FROM public.closure c WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_closure_rb r WHERE r.kind = c.kind AND r.node = c.node AND r.anc = c.anc);
  GET DIAGNOSTICS a = ROW_COUNT;
  INSERT INTO public.closure AS c (node, kind, anc, paths) SELECT r.node, r.kind, r.anc, r.paths FROM pg_temp.core_closure_rb r
    ON CONFLICT (node, kind, anc) DO UPDATE SET paths = EXCLUDED.paths WHERE c.paths <> EXCLUDED.paths;
  GET DIAGNOSTICS b = ROW_COUNT;
  ALTER TABLE public.closure ENABLE TRIGGER USER;
  ANALYZE public.closure;                        -- a rebuilt table needs fresh statistics, or membership writes crawl
  RETURN a + b;
END$$;
