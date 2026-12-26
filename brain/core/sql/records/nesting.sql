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

-- The lock of an `in` link, 7005. A write has it alone, unless it asked to share it (core_write_locks, access/guard.sql). Filing a record made
-- in this same write only adds rows of that record, so writes that do nothing else to filings share the lock and run beside each other.
-- A move, an unfiling, or filing a record that was there before changes what others count on: a write that shares the lock and then does
-- such a thing is refused with 40001 and starts again with the lock alone. Waiting here would have two such writes wait for each other.
CREATE FUNCTION core_filing_lock(record uuid, adds boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF current_setting('core.filing', true) IS DISTINCT FROM 'shared' THEN PERFORM pg_advisory_xact_lock(7005);
  ELSIF adds AND public.core_made_here(record) THEN PERFORM pg_advisory_xact_lock_shared(7005);
  ELSE RAISE EXCEPTION 'this write moves a record that was there before: start again with the filing lock alone' USING ERRCODE = '40001'; END IF;
END$$;

-- One body for both kinds; each kind has its own write lock (7001 member, 7005 in), so the two do not wait for each other.
-- A cycle is refused per kind. A loop that mixes the kinds is not a cycle: no walk follows both.
CREATE FUNCTION link_closure() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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
  IF k = 1 THEN PERFORM pg_advisory_xact_lock(7001); ELSE PERFORM public.core_filing_lock(s, sgn = 1); END IF;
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

-- ---- Upkeep, for the owner: check, compare and repair
-- A difference means a bug or a hand edit: report it, then repair. Never TRUNCATE: it stops every read for the whole rebuild.
-- Every derived table of the core has the same four functions: _rebuilt (what it must be), _diff, _check (how many rows differ) and
-- _repair. operating/report.sql runs every _check.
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
CREATE FUNCTION core_closure_rebuilt() RETURNS TABLE (kind smallint, node uuid, anc uuid, paths bigint)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE up(kind, node, anc) AS (
    SELECT l.kind, l.src, l.dst FROM public.link l WHERE l.kind IN (1, 5)
    UNION ALL                                    -- every path, so the paths can be counted
    SELECT up.kind, up.node, l.dst FROM up JOIN public.link l ON l.kind = up.kind AND l.src = up.anc)
  SELECT up.kind, up.node, up.anc, count(*)::bigint FROM up GROUP BY 1, 2, 3
$$;

-- core_closure_diff(): exactly the rows that are wrong, missing (stored is NULL) or extra (expected is NULL). No lock.
CREATE FUNCTION core_closure_diff() RETURNS TABLE (kind smallint, node uuid, anc uuid, stored bigint, expected bigint)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(c.kind, r.kind), coalesce(c.node, r.node), coalesce(c.anc, r.anc), c.paths, r.paths
  FROM public.closure c FULL JOIN public.core_closure_rebuilt() r ON c.kind = r.kind AND c.node = r.node AND c.anc = r.anc
  WHERE c.paths IS DISTINCT FROM r.paths
$$;

-- Rebuild from the links alone, then fix only the rows that differ. Returns how many rows it changed. It takes both write locks first
-- (7001 member, 7005 in): member and in writes wait for it; reads never do.
CREATE FUNCTION core_closure_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(7001); PERFORM pg_advisory_xact_lock(7005);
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
