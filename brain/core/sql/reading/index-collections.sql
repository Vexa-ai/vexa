-- cgrant: the grants that sit on a collection. Derived, written only by the database.
-- A row (src, kind, dst) is a see or change link src -> dst whose target has at least one node filed in it. core_list and the search read
-- it to find the few collections a caller's side holds grants on, so their cost follows those collections, not the grants held.
-- The end time is not copied: whether a grant is live is read from link, so an expiring grant needs no write here.
SET ROLE core_owner;

CREATE TABLE cgrant (
  src  uuid     NOT NULL,
  kind smallint NOT NULL CHECK (kind IN (2, 3)),
  dst  uuid     NOT NULL,
  PRIMARY KEY (src, kind, dst)
);
CREATE INDEX cgrant_dst ON cgrant (dst);
-- Only the owner's functions read or write it: no grant, and the walls are on with no policy.
ALTER TABLE cgrant ENABLE ROW LEVEL SECURITY;
 ALTER TABLE cgrant FORCE ROW LEVEL SECURITY;

-- Upkeep on every grant and `in` write. A grant on d and the first `in` into d, written at the same moment, must not miss each other:
-- both take one lock before they look (7005: records/nesting.sql says who shares it). A grant write shares it, and only when d already has
-- contents, so a bulk load cannot fill the lock table. The first `in` into d also locks d's row, which every grant on d shares; once d has
-- contents a grant sees them, so later filings into d run beside each other. The last content cannot go meanwhile: that needs 7005 alone.
-- Lock order everywhere: 7005 first, then row locks. core_write_locks (access/guard.sql) takes them all at once, for writes with several.
-- "Does d hold any content" is written "m.dst BETWEEN d AND d", never "m.dst = d". Links of kind `in` pile up on few targets, so for an
-- equality the planner expects a large share of the table to match and scans it, reading everything for a target with no content. A
-- range has no such estimate, and the index answers both cases in one probe.
CREATE FUNCTION cgrant_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link;
BEGIN
  IF TG_OP = 'INSERT' THEN r := NEW; ELSE r := OLD; END IF;
  IF r.kind = 5 THEN
    PERFORM public.core_filing_lock(r.src, TG_OP = 'INSERT');
    -- closure, not link: the other rows of this very statement are in link already, and have not passed here yet
    IF TG_OP = 'INSERT' AND EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = r.dst AND c.kind = 5) THEN RETURN NULL; END IF;
  ELSIF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN PERFORM pg_advisory_xact_lock_shared(7005);
  END IF;
  -- The checks below are new statements, so they read what the other committed. A grant's removal takes the same strength as the lock on the
  -- node that keeps one who can change it (access/guard.sql), so the two never deadlock.
  IF r.kind = 5 OR TG_OP = 'DELETE' THEN PERFORM 1 FROM public.node WHERE id = r.dst FOR NO KEY UPDATE;
  ELSE PERFORM 1 FROM public.node WHERE id = r.dst FOR SHARE; END IF;
  IF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' THEN
      IF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN
        INSERT INTO public.cgrant VALUES (r.src, r.kind, r.dst) ON CONFLICT DO NOTHING;
      END IF;
    ELSE
      DELETE FROM public.cgrant WHERE src = r.src AND kind = r.kind AND dst = r.dst;
    END IF;
  ELSE                                                  -- kind 5: r.dst gains or may lose its last content
    IF TG_OP = 'INSERT' THEN
      INSERT INTO public.cgrant SELECT a.src, a.kind, a.dst FROM public.link a WHERE a.dst = r.dst AND a.kind BETWEEN 2 AND 3 ON CONFLICT DO NOTHING;
    ELSIF NOT EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN
      DELETE FROM public.cgrant WHERE dst = r.dst;
    END IF;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_cgrant_i AFTER INSERT ON link FOR EACH ROW WHEN (NEW.kind IN (2, 3, 5)) EXECUTE FUNCTION cgrant_keep();
CREATE TRIGGER link_cgrant_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (2, 3, 5)) EXECUTE FUNCTION cgrant_keep();

-- ---- Upkeep
-- What cgrant must be, the difference, the count, the repair. For the owner. Never TRUNCATE: reads need it.
CREATE FUNCTION core_cgrant_rebuilt() RETURNS TABLE (src uuid, kind smallint, dst uuid) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT a.src, a.kind, a.dst FROM public.link a WHERE a.kind BETWEEN 2 AND 3 AND EXISTS (SELECT 1 FROM public.link m WHERE m.dst = a.dst AND m.kind = 5)
$$;

CREATE FUNCTION core_cgrant_diff() RETURNS TABLE (src uuid, kind smallint, dst uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(c.src, r.src), coalesce(c.kind, r.kind), coalesce(c.dst, r.dst), CASE WHEN c.src IS NULL THEN 'missing' ELSE 'extra' END
  FROM public.cgrant c FULL JOIN public.core_cgrant_rebuilt() r ON c.src = r.src AND c.kind = r.kind AND c.dst = r.dst
  WHERE c.src IS NULL OR r.src IS NULL
$$;

CREATE FUNCTION core_cgrant_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$ SELECT count(*) FROM public.core_cgrant_diff() $$;

-- The repair holds SHARE on cgrant: grant and `in` writes wait for it (they write cgrant), reads do not. Returns rows changed.
CREATE FUNCTION core_cgrant_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  LOCK TABLE public.cgrant IN SHARE MODE;
  DROP TABLE IF EXISTS pg_temp.core_cgrant_rb;
  CREATE TEMP TABLE core_cgrant_rb ON COMMIT DROP AS SELECT * FROM public.core_cgrant_rebuilt();
  DELETE FROM public.cgrant c WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_cgrant_rb r WHERE r.src = c.src AND r.kind = c.kind AND r.dst = c.dst);
  GET DIAGNOSTICS a = ROW_COUNT;
  INSERT INTO public.cgrant SELECT * FROM pg_temp.core_cgrant_rb ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS b = ROW_COUNT;
  ANALYZE public.cgrant;
  RETURN a + b;
END$$;
