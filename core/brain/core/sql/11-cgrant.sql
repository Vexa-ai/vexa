-- core/sql/11-cgrant.sql · cgrant: the grants that sit on a collection. Derived, written only by the database, rebuildable from link.
-- A row (src, kind, dst) is a live-or-not `see`/`change` link src -> dst (kind 2 or 3) whose target has at least one `in` link
-- pointing at it. core_list (05) and core_search (12) read it to find the few collections a caller's side holds grants on, so their
-- cost follows those collections, not the number of grants held.
-- Proven by: A5 (list through collections 0.40 to 0.47 ms with the table against 2.6 to 129 ms probing every grant; there the
-- table was built by one statement and the trigger was planned, not run). The triggers below are that plan, tested in
-- core/tests/10_derived.py (kept equal to a rebuild after seeded random writes; planted faults found and repaired).
-- The end time is not copied: whether a grant is live is read from link at query time, so an expiring grant needs no write here.
SET ROLE core_owner;

CREATE TABLE cgrant (
  src  uuid     NOT NULL,
  kind smallint NOT NULL CHECK (kind IN (2, 3)),
  dst  uuid     NOT NULL,
  PRIMARY KEY (src, kind, dst)
);
CREATE INDEX cgrant_dst ON cgrant (dst);
-- Nobody but the owner reads or writes it: no grant to the application, and the walls are on with no policy.
ALTER TABLE cgrant ENABLE ROW LEVEL SECURITY; ALTER TABLE cgrant FORCE ROW LEVEL SECURITY;

-- Upkeep on every grant and `in` write. A grant on d and the first `in` into d, written at the same moment, must not both miss
-- each other. Both serialise on the closure trigger's existing lock for `in` writes (advisory 7005): an `in` write takes it
-- exclusively (04 takes the same lock in the same transaction, so it is one lock), a grant write takes it shared, and only when d
-- already has contents. One key per transaction whatever the number of rows, so a bulk load cannot fill the lock table.
-- Lock order everywhere: 7005 first (this trigger fires before link_closure_iud), then row locks (12-search).
-- Known limit: a grant on d racing the very first `in` into d is not serialised (the grant sees no contents and takes no lock);
-- core_cgrant_check finds such a row and core_cgrant_repair fixes it.
-- "Does d hold any content" is written "m.dst BETWEEN d AND d", never "m.dst = d". Why: `in` links pile up on few targets (a
-- queue, a big collection). Once link_other has statistics, the planner expects "dst = $1" to match a large share of it, so
-- for a first-row question (EXISTS) a cached plan takes a sequential scan of link_other and expects to stop at once. For a
-- target with no content (every new node) that scan reads the whole partition, twice for every grant written: with 100,000
-- queue items a 5,000-node statement passed 30 s (core/tests/13_queue.py on PostgreSQL 17, which takes the cheapest-startup
-- path through the partitioned parent; 16 takes the same scan only while link_other is not yet vacuumed). A range has no such
-- estimate (a fixed small share), so the cached plan is the index (dst, kind, src), which answers both cases in one probe.
-- "ORDER BY src LIMIT 1" does not help: it walks link_other_pkey. core/tests/14_plan_skew.py holds the line.
CREATE FUNCTION cgrant_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link;
BEGIN
  IF TG_OP = 'INSERT' THEN r := NEW; ELSE r := OLD; END IF;
  IF r.kind = 5 THEN PERFORM pg_advisory_xact_lock(7005);
  ELSIF EXISTS (SELECT 1 FROM public.link m WHERE m.dst BETWEEN r.dst AND r.dst AND m.kind = 5) THEN PERFORM pg_advisory_xact_lock_shared(7005);
  END IF;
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

-- Upkeep, for the owner, like closure's (10-upkeep): what it must be, the difference, the count, the repair. Never TRUNCATE.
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
