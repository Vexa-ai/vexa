-- The ends of rights, as rows: the last time a holder's right on a record was taken away or ran out (right_end), and where the clock of
-- lapses stands (clock_place). A right_end row is written by a trigger on the facts it stands for, in the transaction that writes them, so
-- rows and facts never disagree; a row is replaced only by a newer one. The readers read the rows and nothing else: a record with no row has
-- no end. right_end is made again whole from the facts by core_right_end_rebuild and counted against them by core_right_end_check.
-- No policy and no grant: only the core's own functions read them.
SET ROLE core_owner;

CREATE TABLE right_end (                   -- holder is the link's src, node its dst
  holder       uuid NOT NULL,
  node         uuid NOT NULL,
  kind         smallint NOT NULL CHECK (kind IN (1, 2, 3, 6)),
  removed_at   timestamptz,                -- the last removal; NULL: never removed
  removed_lid  bigint,
  lapsed_until timestamptz,                -- the last lapse written
  lapsed_lid   bigint,
  lapsed_at    timestamptz,
  PRIMARY KEY (holder, node, kind)
);
CREATE INDEX right_end_back ON right_end (node, kind, holder);

-- Where the lapse clock stands: the Brain's own work, kept here and nowhere else (no fact). One row; until NULL: every past end is read.
CREATE TABLE clock_place (name text PRIMARY KEY CHECK (name = 'lapse'), until timestamptz, tx xid8);
INSERT INTO clock_place VALUES ('lapse', NULL, NULL);

ALTER TABLE right_end ENABLE ROW LEVEL SECURITY;
ALTER TABLE right_end FORCE ROW LEVEL SECURITY;
ALTER TABLE clock_place ENABLE ROW LEVEL SECURITY;
ALTER TABLE clock_place FORCE ROW LEVEL SECURITY;
REVOKE ALL ON right_end, clock_place FROM PUBLIC;

-- ---- What the facts say
-- The end one node-side half stands for, held by h: a removal, or a lapse written.
CREATE FUNCTION core_right_end_row(d public.fact, h uuid) RETURNS public.right_end LANGUAGE sql IMMUTABLE AS $$   -- no SET: inlined, as it is called for every half
  SELECT ROW(h, d.node, (d.body->>'kind')::smallint,
             CASE WHEN d.body->>'op' = 'link.remove' THEN d.at END, CASE WHEN d.body->>'op' = 'link.remove' THEN (d.body->>'lid')::bigint END,
             CASE WHEN d.body->>'op' <> 'link.remove' THEN (d.body->>'until')::timestamptz END,
             CASE WHEN d.body->>'op' <> 'link.remove' THEN (d.body->>'lid')::bigint END,
             CASE WHEN d.body->>'op' <> 'link.remove' THEN d.at END)::public.right_end
$$;

-- A half of a right's end: a removal, or a lapse written, of a member, see, change or owner link.
CREATE FUNCTION core_is_end_half(f public.fact) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$   -- no SET: inlined
  SELECT f.source = 'core' AND f.body->>'kind' IN ('1', '2', '3', '6') AND (f.body->>'op' = 'link.remove' OR f.body->'lapsed' = 'true'::jsonb) $$;

-- The ends a set of halves stands for. A node's half pairs with the holder's half of the same transaction and pair number, among the
-- halves given; nothing rests on the order they were written in. A lapse of a grant to "all" has no holder's half ("all" is no reader to
-- tell): it is "all"'s when the half says so, or, written before halves said so, when "all" holds a grant on the record that ends at the
-- lapse's time. Any other half without its pair stands for no end, whatever left it alone.
CREATE FUNCTION core_right_end_of(halves public.fact[]) RETURNS SETOF public.right_end LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET enable_nestloop = off AS $$   -- the halves are many and their count unknown to the planner: joined by hash
BEGIN
  RETURN QUERY
  WITH h AS MATERIALIZED (SELECT * FROM unnest(halves) h WHERE public.core_is_end_half(h)),
       s AS MATERIALIZED (SELECT DISTINCT h.tx, h.body->'lid' AS lid, h.node FROM h WHERE h.body->>'side' = 'src')
  SELECT (public.core_right_end_row(d::public.fact, coalesce(s.node, public.core_all()))).*
    FROM h d LEFT JOIN s ON s.tx = d.tx AND s.lid = d.body->'lid'
   WHERE d.body->>'side' = 'dst'
     AND (s.node IS NOT NULL
          OR d.body->>'op' <> 'link.remove' AND (d.body->'all' = 'true'::jsonb
             OR NOT d.body ? 'all' AND EXISTS (SELECT 1 FROM public.link_grant l WHERE l.src = public.core_all() AND l.dst = d.node
                                                AND l.kind = (d.body->>'kind')::smallint AND l.until = (d.body->>'until')::timestamptz)));
END$$;

-- The halves of the ends on node-side halves ds, with the holder's halves of their transactions: one look by transaction and pair number.
CREATE FUNCTION core_end_halves(ds public.fact[]) RETURNS public.fact[] LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ds || ARRAY(SELECT h FROM unnest(ds) d JOIN public.fact h ON h.tx = d.tx AND h.source = 'core' AND h.body->>'side' = 'src'
                                                              AND h.body->'lid' = d.body->'lid'
                      WHERE d.body->>'side' = 'dst' AND public.core_is_end_half(d)) $$;

-- ---- Writing a row: the newer end wins, whatever order the transactions commit in
CREATE FUNCTION core_right_end_put(e public.right_end) RETURNS void LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.right_end AS t VALUES (e.*)
  ON CONFLICT (holder, node, kind) DO UPDATE SET
    (removed_at, removed_lid) = (SELECT CASE WHEN n THEN EXCLUDED.removed_at ELSE t.removed_at END, CASE WHEN n THEN EXCLUDED.removed_lid ELSE t.removed_lid END
                                   FROM (SELECT EXCLUDED.removed_at IS NOT NULL AND (t.removed_at IS NULL
                                                OR (EXCLUDED.removed_at, EXCLUDED.removed_lid) > (t.removed_at, t.removed_lid)) AS n) w),
    (lapsed_until, lapsed_lid, lapsed_at) = (SELECT CASE WHEN n THEN EXCLUDED.lapsed_until ELSE t.lapsed_until END,
                                                    CASE WHEN n THEN EXCLUDED.lapsed_lid ELSE t.lapsed_lid END,
                                                    CASE WHEN n THEN EXCLUDED.lapsed_at ELSE t.lapsed_at END
                                               FROM (SELECT EXCLUDED.lapsed_at IS NOT NULL AND (t.lapsed_at IS NULL
                                                            OR (EXCLUDED.lapsed_at, EXCLUDED.lapsed_lid) > (t.lapsed_at, t.lapsed_lid)) AS n) w)
$$;

-- ---- The writers: triggers on the facts
-- The halves of one statement are paired among themselves (records/history.sql writes both of a link in one statement); a node's half left
-- alone is paired with a holder's half an earlier statement of the same transaction wrote (records/ends.sql, the clock's lapse).
CREATE FUNCTION fact_right_end() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE hs public.fact[] := ARRAY(SELECT b FROM born b WHERE public.core_is_end_half(b));
BEGIN
  IF cardinality(hs) = 0 THEN RETURN NULL; END IF;
  hs := hs || public.core_end_halves(ARRAY(SELECT d FROM unnest(hs) d WHERE d.body->>'side' = 'dst'
                                              AND NOT EXISTS (SELECT 1 FROM unnest(hs) s WHERE s.tx = d.tx AND s.body->>'side' = 'src'
                                                                 AND s.body->'lid' = d.body->'lid')));
  PERFORM public.core_right_end_put(e) FROM public.core_right_end_of(hs) e;
  RETURN NULL;
END$$;
CREATE TRIGGER fact_right_end AFTER INSERT ON fact REFERENCING NEW TABLE AS born FOR EACH STATEMENT EXECUTE FUNCTION fact_right_end();

-- Facts go only with an erase. Each row whose facts went is made again from what is left.
CREATE FUNCTION fact_rights_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE ns uuid[];
BEGIN
  ns := ARRAY(SELECT g.node FROM gone g WHERE g.source = 'core' AND g.body->>'side' = 'dst' AND g.body->>'kind' IN ('1', '2', '3', '6')
              UNION SELECT d.node FROM gone g JOIN public.fact d ON d.tx = g.tx AND d.source = 'core' AND d.body->>'side' = 'dst'
                                                                AND d.body->'lid' = g.body->'lid'
               WHERE g.source = 'core' AND g.body->>'side' = 'src' AND g.body->>'kind' IN ('1', '2', '3', '6'));
  IF cardinality(ns) > 0 THEN PERFORM public.core_right_end_redo(ns); END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER fact_rights_gone AFTER DELETE ON fact REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION fact_rights_gone();

-- The rows of these nodes, made again from their facts.
CREATE FUNCTION core_right_end_redo(ns uuid[]) RETURNS void LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  DELETE FROM public.right_end WHERE node = ANY (ns);
  SELECT public.core_right_end_put(e)
    FROM unnest(ns) x(node),
         LATERAL public.core_right_end_of(public.core_end_halves(ARRAY(SELECT f FROM public.fact f WHERE f.node = x.node AND f.source = 'core'
                                                  AND f.body->>'kind' IN ('1', '2', '3', '6') AND f.body->>'side' = 'dst'))) e;
$$;


-- ---- Made again from the facts, and counted against them
-- What the facts make of each table, whole.
-- The last removal and the last lapse of each holder, record and kind.
CREATE FUNCTION core_right_end_from_facts() RETURNS SETOF public.right_end LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH e AS (       -- each node-side half with the holder's half of its transaction and pair number, joined row by row: no array of all
    SELECT (public.core_right_end_row(d, coalesce(s.node, public.core_all()))).*
      FROM public.fact d
      LEFT JOIN LATERAL (SELECT h.node FROM public.fact h WHERE h.tx = d.tx AND h.source = 'core' AND h.body->>'side' = 'src'
                            AND h.body->'lid' = d.body->'lid' AND public.core_is_end_half(h) LIMIT 1) s ON true
     WHERE d.source = 'core' AND d.body->>'side' = 'dst' AND d.body->>'kind' IN ('1', '2', '3', '6') AND public.core_is_end_half(d)
       AND (s.node IS NOT NULL
            OR d.body->>'op' <> 'link.remove' AND (d.body->'all' = 'true'::jsonb
               OR NOT d.body ? 'all' AND EXISTS (SELECT 1 FROM public.link_grant l WHERE l.src = public.core_all() AND l.dst = d.node
                                                  AND l.kind = (d.body->>'kind')::smallint AND l.until = (d.body->>'until')::timestamptz))))
  SELECT holder, node, kind, r.removed_at, r.removed_lid, l.lapsed_until, l.lapsed_lid, l.lapsed_at
    FROM (SELECT DISTINCT ON (holder, node, kind) holder, node, kind, e.removed_at, e.removed_lid FROM e WHERE e.removed_at IS NOT NULL
           ORDER BY holder, node, kind, e.removed_at DESC, e.removed_lid DESC) r
    FULL JOIN (SELECT DISTINCT ON (holder, node, kind) holder, node, kind, e.lapsed_until, e.lapsed_lid, e.lapsed_at FROM e WHERE e.lapsed_at IS NOT NULL
                ORDER BY holder, node, kind, e.lapsed_at DESC, e.lapsed_lid DESC) l USING (holder, node, kind)
$$;

-- How many rows differ from what the facts make: one too many and one missing count one each.
CREATE FUNCTION core_right_end_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH r AS MATERIALIZED (SELECT * FROM public.core_right_end_from_facts()), s AS MATERIALIZED (SELECT * FROM public.right_end)
  SELECT (SELECT count(*) FROM (SELECT * FROM s EXCEPT ALL SELECT * FROM r) x) + (SELECT count(*) FROM (SELECT * FROM r EXCEPT ALL SELECT * FROM s) y)
$$;

-- Each table made again whole from the facts, read once. Only core_made_rebuild runs it, with the door shut (operating/made.sql), so it takes
-- no lock of its own. -> how many rows differed before
CREATE FUNCTION core_right_end_rebuild() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  CREATE TEMP TABLE core_right_end_rb ON COMMIT DROP AS SELECT * FROM public.core_right_end_from_facts();
  SELECT (SELECT count(*) FROM (SELECT * FROM public.right_end EXCEPT ALL SELECT * FROM pg_temp.core_right_end_rb) x)
       + (SELECT count(*) FROM (SELECT * FROM pg_temp.core_right_end_rb EXCEPT ALL SELECT * FROM public.right_end) y) INTO c;
  DELETE FROM public.right_end; INSERT INTO public.right_end SELECT * FROM pg_temp.core_right_end_rb;
  DROP TABLE pg_temp.core_right_end_rb;
  RETURN c;
END$$;
