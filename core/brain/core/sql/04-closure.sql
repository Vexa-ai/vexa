-- core/sql/04-closure.sql · closure is kept by the database, exactly, for both kinds. No application code writes it.
-- Proven by: A2 (path counts; 0 differences after 10,000 random and 16,000 concurrent operations), A16 (two kinds, one lock per kind,
-- collection depth), A10 (uuid ids). A11: finer locks were not worth it; one lock per kind stays.
SET ROLE core_owner;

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
  PERFORM pg_advisory_xact_lock(7000 + k);   -- writes of one kind are serialised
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
