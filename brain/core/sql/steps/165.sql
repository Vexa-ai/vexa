-- What         rights in force as rows beside the change record: each writer's newest sight mark on a record, the last time a holder's
--              right of a kind on a record was taken away or ran out, and where the clock of lapses stands. Triggers on fact write them in
--              the transaction of the act; a fill writes what the facts already say, a bounded number of facts a call in the order of their transactions, beside the work
-- Rows         none is written, changed or deleted: six new tables, empty. The fill places itself at its first call. Nothing reads the new
--              rows yet
-- Access       nobody sees or changes anything they could not before: the tables have no policy and no grant. The application may call
--              core_sight_mark_now, which gives a record's sight mark only to who may read it there, as a read of the facts does
-- Way back     steps/165.undo.sql, after 153's: the triggers, functions and tables dropped. The rows are made again from the facts at any time
-- from_sql: bd084b36ee01e745
-- compat_min: 56
-- locks_shared: fact
SET ROLE core_owner;

CREATE TABLE sight_mark (                  -- the newest grant-sight mark of one writer on one record for one group
  node        uuid NOT NULL,
  grp         uuid NOT NULL,
  src         text NOT NULL,               -- the mark's source, which is also its kind
  writer      uuid NOT NULL,
  fact        bigint NOT NULL,
  at          timestamptz NOT NULL,
  grant_id    uuid,                        -- the permission it names; NULL when it names none in the form the readers take
  dropped     boolean NOT NULL,
  change_only boolean NOT NULL,            -- read only by those who may change the record
  until       jsonb,                       -- the mark's end of the sight, as written
  PRIMARY KEY (node, grp, src, writer)
);
CREATE INDEX sight_mark_grant ON sight_mark (grant_id) WHERE NOT dropped;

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

CREATE TABLE clock_place (name text PRIMARY KEY, until timestamptz, tx xid8, fact bigint NOT NULL);

ALTER TABLE sight_mark ENABLE ROW LEVEL SECURITY;
ALTER TABLE sight_mark FORCE ROW LEVEL SECURITY;
ALTER TABLE right_end ENABLE ROW LEVEL SECURITY;
ALTER TABLE right_end FORCE ROW LEVEL SECURITY;
ALTER TABLE clock_place ENABLE ROW LEVEL SECURITY;
ALTER TABLE clock_place FORCE ROW LEVEL SECURITY;
REVOKE ALL ON sight_mark, right_end, clock_place FROM PUBLIC;

-- ---- What the facts say
-- A sight mark, as the readers take it: a group that is a uuid, a grant that is a lowercase uuid string.
CREATE FUNCTION core_sight_mark_of(f public.fact) RETURNS public.sight_mark LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ROW(f.node, (f.body->>'group')::uuid, f.source, f.by, f.id, f.at,
             CASE WHEN jsonb_typeof(f.body->'grant') = 'string'
                   AND f.body->>'grant' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN (f.body->>'grant')::uuid END,
             f.body ? 'dropped',
             public.core_fact_change_only(f.source, f.body, ARRAY(SELECT r.source FROM public.core_reserved_source r)), f.body->'until')::public.sight_mark
   WHERE f.source = 'grant-sight' AND f.body->>'kind' = f.source AND pg_input_is_valid(f.body->>'group', 'uuid')
$$;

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
-- halves given; nothing rests on the order they were written in. A lapse half that says it is everybody's ("all": a grant to everybody
-- keeps no half on its node) is held by everybody; any other half without its pair stands for no end, whatever left it alone.
CREATE FUNCTION core_right_end_of(halves public.fact[]) RETURNS SETOF public.right_end LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET enable_nestloop = off AS $$   -- the halves are many and their count unknown to the planner: joined by hash
BEGIN
  RETURN QUERY
  WITH h AS MATERIALIZED (SELECT * FROM unnest(halves) h WHERE public.core_is_end_half(h)),
       s AS MATERIALIZED (SELECT DISTINCT h.tx, h.body->'lid' AS lid, h.node FROM h WHERE h.body->>'side' = 'src')
  SELECT (public.core_right_end_row(d::public.fact, coalesce(s.node, '00000000-0000-0000-0000-000000000001'::uuid))).*
    FROM h d LEFT JOIN s ON s.tx = d.tx AND s.lid = d.body->'lid'
   WHERE d.body->>'side' = 'dst' AND (s.node IS NOT NULL OR (d.body->'all' = 'true'::jsonb AND d.body->>'op' <> 'link.remove'));
END$$;

-- The halves of the ends on node-side halves ds, with the holder's halves of their transactions: one look by transaction and pair number.
CREATE FUNCTION core_end_halves(ds public.fact[]) RETURNS public.fact[] LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ds || ARRAY(SELECT h FROM unnest(ds) d JOIN public.fact h ON h.tx = d.tx AND h.source = 'core' AND h.body->>'side' = 'src'
                                                              AND h.body->'lid' = d.body->'lid'
                      WHERE d.body->>'side' = 'dst' AND public.core_is_end_half(d)) $$;

-- ---- Writing a row: the newer end or mark wins, whatever order the transactions commit in
CREATE FUNCTION core_sight_mark_put(m public.sight_mark) RETURNS void LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.sight_mark AS t VALUES (m.*)
  ON CONFLICT (node, grp, src, writer) DO UPDATE SET fact = EXCLUDED.fact, at = EXCLUDED.at, grant_id = EXCLUDED.grant_id,
         dropped = EXCLUDED.dropped, change_only = EXCLUDED.change_only, until = EXCLUDED.until
   WHERE (EXCLUDED.at, EXCLUDED.fact) > (t.at, t.fact)
$$;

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

CREATE FUNCTION fact_sight_mark() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_sight_mark_put(m) FROM public.core_sight_mark_of(NEW) m WHERE m.node IS NOT NULL;
  RETURN NULL;
END$$;
CREATE TRIGGER fact_sight_mark AFTER INSERT ON fact FOR EACH ROW
  WHEN (NEW.source = 'grant-sight') EXECUTE FUNCTION fact_sight_mark();

CREATE FUNCTION fact_clock_place() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.node = (SELECT public.core_key_id_of(w, 'core:lapse') FROM public.core_worker() w WHERE w IS NOT NULL) THEN
    INSERT INTO public.clock_place AS t (name, until, tx, fact) VALUES ('lapse', (NEW.body->>'until')::timestamptz, (NEW.body->>'tx')::xid8, NEW.id)
    ON CONFLICT (name) DO UPDATE SET until = EXCLUDED.until, tx = EXCLUDED.tx, fact = EXCLUDED.fact WHERE EXCLUDED.fact > t.fact;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER fact_clock_place AFTER INSERT ON fact FOR EACH ROW
  WHEN (NEW.source = 'clock' AND NEW.body->>'op' = 'lapse.mark') EXECUTE FUNCTION fact_clock_place();

-- Facts go only with an erase, which holds fact and link for itself: each row whose facts went is made again from what is left.
CREATE FUNCTION fact_rights_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE ns uuid[];
BEGIN
  DELETE FROM public.sight_mark m USING gone g
   WHERE g.source = 'grant-sight' AND m.node = g.node AND m.fact = g.id;
  PERFORM public.core_sight_mark_put(m)
     FROM (SELECT DISTINCT g.node FROM gone g WHERE g.source = 'grant-sight') x,
          LATERAL (SELECT public.core_sight_mark_of(f) m FROM public.fact f WHERE f.node = x.node AND f.source = 'grant-sight') y
    WHERE (y.m).node IS NOT NULL;
  ns := ARRAY(SELECT g.node FROM gone g WHERE g.source = 'core' AND g.body->>'side' = 'dst' AND g.body->>'kind' IN ('1', '2', '3', '6')
              UNION SELECT d.node FROM gone g JOIN public.fact d ON d.tx = g.tx AND d.source = 'core' AND d.body->>'side' = 'dst'
                                                                AND d.body->'lid' = g.body->'lid'
               WHERE g.source = 'core' AND g.body->>'side' = 'src' AND g.body->>'kind' IN ('1', '2', '3', '6'));
  IF cardinality(ns) > 0 THEN PERFORM public.core_right_end_redo(ns); END IF;
  DELETE FROM public.clock_place c USING gone g WHERE c.fact = g.id AND g.source = 'clock';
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

-- ---- The fill, for a database with facts older than these rows
-- It reads the facts in the order of their transactions, a bounded number a call, and merges what they say into the rows, beside the
-- writers: both only ever keep the newer, so the order they meet in changes nothing. A call may end inside a transaction: the halves still
-- without their pair wait in rights_fill_half, which holds no more than what the call before left of the transaction being read. Its one
-- row says where it stands; the first call makes it and reads every transaction before its own (the step's trigger, made under a lock that
-- waits for every writer of facts, sees all after). A new database is filled from the start.
CREATE TABLE rights_fill (
  name    text PRIMARY KEY,
  tx      xid8 NOT NULL DEFAULT '0',     -- the last fact read, by (tx, id)
  fid     bigint NOT NULL DEFAULT 0,
  upto    xid8,                          -- the transaction of the first call: the fill reads those before it
  done    boolean NOT NULL DEFAULT false,
  stopped boolean NOT NULL DEFAULT false  -- set by whoever runs the database: the fill waits until it is unset
);
CREATE TABLE rights_fill_half (tx xid8 NOT NULL, lid bigint NOT NULL, side text NOT NULL, f public.fact NOT NULL, PRIMARY KEY (tx, lid, side));
ALTER TABLE rights_fill ENABLE ROW LEVEL SECURITY;
ALTER TABLE rights_fill FORCE ROW LEVEL SECURITY;
ALTER TABLE rights_fill_half ENABLE ROW LEVEL SECURITY;
ALTER TABLE rights_fill_half FORCE ROW LEVEL SECURITY;
REVOKE ALL ON rights_fill, rights_fill_half FROM PUBLIC;

CREATE FUNCTION core_rights_filled() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.rights_fill f WHERE f.name = 'rights' AND f.done) $$;

-- ---- Made again from the facts, compared, checked, repaired
CREATE FUNCTION core_sight_mark_rebuilt() RETURNS SETOF public.sight_mark LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT ON (m.node, m.grp, m.src, m.writer) m.*
    FROM public.fact f, LATERAL public.core_sight_mark_of(f) m
   WHERE f.body->>'kind' = 'grant-sight' AND m.node IS NOT NULL
   ORDER BY m.node, m.grp, m.src, m.writer, m.at DESC, m.fact DESC
$$;

-- The rows a set of halves makes: the last removal and the last lapse of each holder, record and kind.
CREATE FUNCTION core_right_end_merged(halves public.fact[]) RETURNS SETOF public.right_end LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH e AS (SELECT * FROM public.core_right_end_of(halves))
  SELECT holder, node, kind, r.removed_at, r.removed_lid, l.lapsed_until, l.lapsed_lid, l.lapsed_at
    FROM (SELECT DISTINCT ON (holder, node, kind) holder, node, kind, e.removed_at, e.removed_lid FROM e WHERE e.removed_at IS NOT NULL
           ORDER BY holder, node, kind, e.removed_at DESC, e.removed_lid DESC) r
    FULL JOIN (SELECT DISTINCT ON (holder, node, kind) holder, node, kind, e.lapsed_until, e.lapsed_lid, e.lapsed_at FROM e WHERE e.lapsed_at IS NOT NULL
                ORDER BY holder, node, kind, e.lapsed_at DESC, e.lapsed_lid DESC) l USING (holder, node, kind)
$$;

CREATE FUNCTION core_right_end_rebuilt() RETURNS SETOF public.right_end LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT * FROM public.core_right_end_merged(ARRAY(SELECT f FROM public.fact f WHERE f.body->>'kind' IN ('1', '2', '3', '6') AND public.core_is_end_half(f)))
$$;

-- The rows of one record, from its own facts and the holders' halves of the same transactions.
CREATE FUNCTION core_right_end_of_node(n uuid) RETURNS SETOF public.right_end LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT * FROM public.core_right_end_merged(public.core_end_halves(ARRAY(SELECT f FROM public.fact f WHERE f.node = n
           AND f.body->>'kind' IN ('1', '2', '3', '6') AND f.body->>'side' = 'dst' AND public.core_is_end_half(f))))
$$;
CREATE FUNCTION core_sight_mark_of_node(n uuid) RETURNS SETOF public.sight_mark LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT ON (m.grp, m.src, m.writer) m.*
    FROM public.fact f, LATERAL public.core_sight_mark_of(f) m
   WHERE f.node = n AND f.body->>'kind' = 'grant-sight' AND m.node IS NOT NULL
   ORDER BY m.grp, m.src, m.writer, m.at DESC, m.fact DESC
$$;

CREATE FUNCTION core_clock_place_rebuilt() RETURNS SETOF public.clock_place LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'lapse'::text, (f.body->>'until')::timestamptz, (f.body->>'tx')::xid8, f.id FROM public.fact f
   WHERE f.node = (SELECT public.core_key_id_of(w, 'core:lapse') FROM public.core_worker() w WHERE w IS NOT NULL) AND f.source = 'clock' AND f.body->>'op' = 'lapse.mark'
   ORDER BY f.id DESC LIMIT 1
$$;

CREATE FUNCTION core_rights_now_diff() RETURNS TABLE (tab text, key text, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH r AS MATERIALIZED (SELECT * FROM public.core_sight_mark_rebuilt()), s AS MATERIALIZED (SELECT * FROM public.sight_mark)
  SELECT 'sight_mark', concat_ws(' ', x.node, x.grp, x.src, x.writer), 'extra' FROM (SELECT * FROM s EXCEPT SELECT * FROM r) x
  UNION ALL SELECT 'sight_mark', concat_ws(' ', y.node, y.grp, y.src, y.writer), 'missing' FROM (SELECT * FROM r EXCEPT SELECT * FROM s) y
  UNION ALL (WITH r AS MATERIALIZED (SELECT * FROM public.core_right_end_rebuilt()), s AS MATERIALIZED (SELECT * FROM public.right_end)
    SELECT 'right_end', concat_ws(' ', x.holder, x.node, x.kind), 'extra' FROM (SELECT * FROM s EXCEPT SELECT * FROM r) x
    UNION ALL SELECT 'right_end', concat_ws(' ', y.holder, y.node, y.kind), 'missing' FROM (SELECT * FROM r EXCEPT SELECT * FROM s) y)
  UNION ALL (WITH r AS MATERIALIZED (SELECT * FROM public.core_clock_place_rebuilt()), s AS MATERIALIZED (SELECT * FROM public.clock_place)
    SELECT 'clock_place', x.name, 'extra' FROM (SELECT * FROM s EXCEPT SELECT * FROM r) x
    UNION ALL SELECT 'clock_place', y.name, 'missing' FROM (SELECT * FROM r EXCEPT SELECT * FROM s) y)
$$;

-- A row the fill has not reached yet is no fault.
CREATE FUNCTION core_rights_now_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_rights_now_diff() d WHERE d.what <> 'missing' OR public.core_rights_filled() $$;

CREATE FUNCTION core_rights_now_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  LOCK TABLE public.fact IN SHARE MODE;                -- reads go on, writes wait
  SELECT count(*) INTO c FROM public.core_rights_now_diff();
  DELETE FROM public.sight_mark; INSERT INTO public.sight_mark SELECT * FROM public.core_sight_mark_rebuilt();
  DELETE FROM public.right_end; INSERT INTO public.right_end SELECT * FROM public.core_right_end_rebuilt();
  DELETE FROM public.clock_place; INSERT INTO public.clock_place SELECT * FROM public.core_clock_place_rebuilt();
  RETURN c;
END$$;

-- At most lim facts read, in the order of their transactions. -> how many it read; 0 once done.
CREATE OR REPLACE FUNCTION core_rights_fill_more(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
SET lock_timeout = '200ms' AS $$
DECLARE p public.rights_fill; fs public.fact[]; n int; want int := greatest(coalesce(lim, 500), 1);
BEGIN
  IF public.core_rights_filled() THEN RETURN 0; END IF;   -- once done, a call reads one row and takes no lock
  LOCK TABLE public.core_erasing IN SHARE MODE;   -- an erase marks itself there first: a call never runs beside one, so it never puts
                                                  -- back a row that an erase took; it waits 200 ms at most and leaves the turn to the next
  IF NOT EXISTS (SELECT 1 FROM public.rights_fill) THEN
    INSERT INTO public.rights_fill (name, upto) VALUES ('rights', pg_current_xact_id()) ON CONFLICT (name) DO NOTHING;
    INSERT INTO public.clock_place SELECT * FROM public.core_clock_place_rebuilt() ON CONFLICT (name) DO NOTHING;
  END IF;
  SELECT * INTO p FROM public.rights_fill WHERE name = 'rights' AND NOT done AND NOT stopped FOR UPDATE SKIP LOCKED;
  IF NOT FOUND THEN RETURN 0; END IF;
  fs := ARRAY(SELECT f FROM public.fact f WHERE (f.tx, f.id) > (p.tx, p.fid) AND f.tx < p.upto ORDER BY f.tx, f.id LIMIT want);
  n := cardinality(fs);
  PERFORM public.core_sight_mark_put(m) FROM unnest(fs) f, LATERAL public.core_sight_mark_of(f) m WHERE m.node IS NOT NULL;
  INSERT INTO public.rights_fill_half SELECT f.tx, (f.body->>'lid')::bigint, f.body->>'side', f FROM unnest(fs) f
   WHERE public.core_is_end_half(f) AND f.body->>'side' IN ('src', 'dst') ON CONFLICT DO NOTHING;
  PERFORM public.core_right_end_put(e) FROM public.core_right_end_of(ARRAY(   -- the pairs this call's halves complete
    SELECT h.f FROM public.rights_fill_half h
     WHERE (h.tx, h.lid) IN (SELECT f.tx, (f.body->>'lid')::bigint FROM unnest(fs) f WHERE public.core_is_end_half(f)))) e;
  DELETE FROM public.rights_fill_half h                                     -- what was paired, and what a finished transaction left alone
   WHERE h.tx < coalesce(fs[n].tx, p.upto) OR n < want
      OR (h.tx, h.lid) IN (SELECT x.tx, x.lid FROM public.rights_fill_half x GROUP BY 1, 2 HAVING count(*) = 2)
      OR (h.side = 'dst' AND (h.f).body->'all' = 'true'::jsonb);
  UPDATE public.rights_fill SET tx = coalesce(fs[n].tx, p.tx), fid = coalesce(fs[n].id, p.fid), done = n < want WHERE name = 'rights';
  RETURN n;
EXCEPTION WHEN lock_not_available THEN RETURN 0;   -- an erase or another call holds its lock: the next drain goes on
END$$;

-- ---- Whether the readers take the rows
-- Only when whoever runs the database has set rights_read_rows to {"on": true} in core_setting and the fill has ended. No row, or anything
-- else in it, is off: the readers read the facts as before. The application may read core_setting but not write it; setting it back to off
-- takes effect at the next statement.
CREATE FUNCTION core_rights_read_rows() RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT s.value->'on' = 'true'::jsonb FROM public.core_setting s WHERE s.key = 'rights_read_rows'), false)
     AND public.core_rights_filled() $$;

-- A reader that would give sight from a missing row asks the facts of that one record instead, and each time the facts hold a mark the
-- rows lack it writes the line «rights in force: a hole» to the server's log, where it is counted within minutes. A reader may run in a
-- transaction that writes nothing, so it keeps no count of its own; the compare in pieces counts what it finds.

-- The newest sight mark on x for the group grp, as its body says it: {"dropped": true} when dropped, its "until", and its "grant". Only
-- what the caller may read: nothing of a record it may not see, and a mark kept for those who may change x only to them. From the rows
-- while they are read; a record with no row asks its own marks, by fact_kind_newest.
CREATE FUNCTION core_sight_mark_now(x uuid, grp uuid) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE m public.sight_mark; b jsonb; c boolean;
BEGIN
  IF x IS NULL OR grp IS NULL THEN RETURN NULL; END IF;
  SELECT a.chg INTO c FROM public.core_access(ARRAY[x]) a;
  IF NOT FOUND OR NOT (c OR NOT public.core_fact_change_only('grant-sight', '{}'::jsonb, ARRAY(SELECT r.source FROM public.core_reserved_source r))) THEN
    RETURN NULL;
  END IF;
  IF public.core_rights_read_rows() THEN
    SELECT * INTO m FROM public.sight_mark s WHERE s.node = x AND s.grp = core_sight_mark_now.grp AND s.src = 'grant-sight'
     ORDER BY s.at DESC, s.fact DESC LIMIT 1;
    IF FOUND THEN
      RETURN jsonb_strip_nulls(jsonb_build_object('kind', 'grant-sight', 'group', m.grp, 'grant', m.grant_id, 'until', m.until))
             || CASE WHEN m.dropped THEN '{"dropped": true}'::jsonb ELSE '{}'::jsonb END;
    END IF;
  END IF;
  SELECT f.body INTO b FROM public.fact f WHERE f.node = x AND f.body->>'kind' = 'grant-sight' AND f.source = 'grant-sight'
     AND f.body->>'group' = grp::text ORDER BY f.id DESC LIMIT 1;
  IF b IS NOT NULL AND public.core_rights_read_rows() THEN RAISE LOG 'rights in force: a hole in sight_mark on %', x; END IF;
  RETURN b;
END$$;
GRANT EXECUTE ON FUNCTION core_sight_mark_now(uuid, uuid) TO core_app;

-- ---- The compare in pieces, for the worker
-- A cursor over records: a call compares the rows of the next records that have a row or a fact of a right's end or a mark with their
-- facts, one after the other while its time lasts, and makes again from the facts the rows of each record that differs. No lock on fact: a
-- row a writer changes meanwhile is its own, and the next pass sees it. A call runs only when the last one is pace seconds old, so a brain
-- at rest pays one row read a tick. rights_check holds the cursor, what the running pass found, and what the last whole pass found.
CREATE TABLE rights_check (name text PRIMARY KEY, node uuid, found bigint NOT NULL DEFAULT 0, last bigint, passed_at timestamptz,
                           next_at timestamptz NOT NULL DEFAULT now());
ALTER TABLE rights_check ENABLE ROW LEVEL SECURITY;
ALTER TABLE rights_check FORCE ROW LEVEL SECURITY;
REVOKE ALL ON rights_check FROM PUBLIC;

-- The next records after a, at most lim, each read giving distinct records in order. Where a read gave lim, what lies after its last
-- record is not known yet: the list ends at the smallest such last record. whole: no read was cut, so the list reaches the end.
CREATE FUNCTION core_rights_next(a uuid, lim int, OUT ns uuid[], OUT whole boolean) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH r(ns) AS (
    SELECT ARRAY(SELECT DISTINCT f.node FROM public.fact f WHERE f.body->>'kind' = k AND f.node > a ORDER BY 1 LIMIT lim)
      FROM unnest(ARRAY['1', '2', '3', '6', 'grant-sight']) k
    UNION ALL SELECT ARRAY(SELECT DISTINCT e.node FROM public.right_end e WHERE e.node > a ORDER BY 1 LIMIT lim)
    UNION ALL SELECT ARRAY(SELECT DISTINCT s.node FROM public.sight_mark s WHERE s.node > a ORDER BY 1 LIMIT lim)),
  cut AS (SELECT (SELECT r.ns[lim] FROM r WHERE cardinality(r.ns) = lim ORDER BY 1 LIMIT 1) AS c)   -- no min() for uuid
  SELECT ARRAY(SELECT DISTINCT x FROM r, unnest(r.ns) x WHERE cut.c IS NULL OR x <= cut.c ORDER BY 1), cut.c IS NULL FROM cut
$$;

-- Whether the rows of record n are what its facts say.
CREATE FUNCTION core_rights_node_ok(n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH r AS MATERIALIZED (SELECT * FROM public.core_right_end_of_node(n)), m AS MATERIALIZED (SELECT * FROM public.core_sight_mark_of_node(n))
  SELECT NOT EXISTS ((SELECT * FROM r) EXCEPT (SELECT * FROM public.right_end e WHERE e.node = n))
     AND NOT EXISTS ((SELECT * FROM public.right_end e WHERE e.node = n) EXCEPT (SELECT * FROM r))
     AND NOT EXISTS ((SELECT * FROM m) EXCEPT (SELECT * FROM public.sight_mark s WHERE s.node = n))
     AND NOT EXISTS ((SELECT * FROM public.sight_mark s WHERE s.node = n) EXCEPT (SELECT * FROM m))
$$;

-- -> how many records it compared; 0 when not due, or while the fill runs. ms: the time it may take; pace: seconds between two calls.
CREATE FUNCTION core_rights_check_more(ms numeric, pace numeric DEFAULT 10) RETURNS int LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE p public.rights_check; nx record; n uuid; done int := 0; bad int := 0; t0 timestamptz := clock_timestamp(); whole boolean;
BEGIN
  IF coalesce(ms, 0) <= 0 OR NOT public.core_rights_filled() THEN RETURN 0; END IF;
  SELECT * INTO p FROM public.rights_check WHERE name = 'rights' AND next_at <= now() FOR UPDATE SKIP LOCKED;
  IF NOT FOUND THEN
    INSERT INTO public.rights_check (name) VALUES ('rights') ON CONFLICT (name) DO NOTHING;
    RETURN 0;
  END IF;
  nx := public.core_rights_next(coalesce(p.node, '00000000-0000-0000-0000-000000000000'), 50);
  whole := nx.whole;
  FOREACH n IN ARRAY nx.ns LOOP
    IF done > 0 AND clock_timestamp() - t0 > ms * interval '1 millisecond' THEN whole := false; EXIT; END IF;
    IF NOT public.core_rights_node_ok(n) THEN
      PERFORM public.core_right_end_redo(ARRAY[n]);
      DELETE FROM public.sight_mark s WHERE s.node = n;
      PERFORM public.core_sight_mark_put(m) FROM public.core_sight_mark_of_node(n) m;
      bad := bad + 1;
    END IF;
    p.node := n; done := done + 1;
  END LOOP;
  IF whole THEN                                          -- the pass is whole: the clock's place, and again from the first record
    IF EXISTS ((SELECT * FROM public.clock_place) EXCEPT (SELECT * FROM public.core_clock_place_rebuilt()))
       OR EXISTS ((SELECT * FROM public.core_clock_place_rebuilt()) EXCEPT (SELECT * FROM public.clock_place)) THEN
      DELETE FROM public.clock_place; INSERT INTO public.clock_place SELECT * FROM public.core_clock_place_rebuilt(); bad := bad + 1;
    END IF;
    UPDATE public.rights_check SET node = NULL, found = 0, last = p.found + bad, passed_at = now(), next_at = now() + pace * interval '1 second'
     WHERE name = 'rights';
  ELSE
    UPDATE public.rights_check SET node = p.node, found = p.found + bad, next_at = now() + pace * interval '1 second' WHERE name = 'rights';
  END IF;
  RETURN done;
END$$;

-- The holes the compare in pieces found in its last whole pass and in the one running.
CREATE FUNCTION core_rights_holes() RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT coalesce(c.last, 0) + c.found FROM public.rights_check c WHERE c.name = 'rights'), 0) $$;

-- The class of every table, the new ones with theirs.
CREATE OR REPLACE FUNCTION core_table_class() RETURNS TABLE (name text, class text, ends text) LANGUAGE sql IMMUTABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT * FROM (VALUES
  ('node', 'truth', 'never'),
  ('link', 'truth', 'never'),
  ('link_member', 'truth', 'never'),
  ('link_grant', 'truth', 'never'),
  ('link_other', 'truth', 'never'),
  ('fact', 'truth', 'never'),
  ('core_reserved_source', 'now', 'never'),
  ('closure', 'made', 'made again'),
  ('core_creator', 'now', 'with its record'),
  ('core_setting', 'now', 'never'),
  ('node_end', 'made', 'made again'),
  ('core_carry', 'work', 'after a term'),
  ('core_operator_id', 'now', 'never'),
  ('core_pass', 'work', 'after a term'),
  ('core_declared_right', 'now', 'with its record'),
  ('core_declared_node', 'now', 'with its record'),
  ('core_sweeping', 'work', 'after a term'),
  ('core_erasing', 'work', 'with its transaction'),
  ('lapse_sweep', 'work', 'after a term'),
  ('core_write_row', 'now', 'never'),
  ('core_write_decision', 'now', 'never'),
  ('durable_mark', 'work', 'after a term'),
  ('core_worker_id', 'now', 'never'),
  ('run', 'work', 'after a term'),
  ('run_kept', 'work', 'after a term'),
  ('landed', 'made', 'made again'),
  ('landed_kind', 'made', 'made again'),
  ('landed_decl', 'made', 'made again'),
  ('landed_hold', 'made', 'made again'),
  ('landed_name', 'made', 'made again'),       -- the names a package's Setups listed, kept while its row in landed stays
  ('core_write_rule_yes', 'now', 'never'),
  ('core_place', 'now', 'with its record'),
  ('core_boxes', 'now', 'with its record'),
  ('core_vouched', 'now', 'with its record'),
  ('node_head', 'made', 'made again'),
  ('head_fill_made', 'work', 'after a term'),
  ('cgrant', 'made', 'made again'),
  ('search_idx', 'made', 'made again'),
  ('core_search_fill', 'now', 'never'),
  ('search_doc', 'made', 'made again'),
  ('search_doc_fill', 'now', 'never'),
  ('search_pending', 'work', 'after a term'),
  ('search_drain_at', 'now', 'never'),
  ('sort_entry', 'made', 'made again'),
  ('sort_kind', 'made', 'made again'),
  ('queue_open', 'work', 'after a term'),
  ('tool_session', 'work', 'after a term'),
  ('meter', 'made', 'never'),
  ('node_key', 'made', 'made again'),         -- an erase takes the row with the key record it is made from
  ('node_rev', 'made', 'made again'),         -- an erase takes the row with the edit record it is made from
  ('sort_key', 'made', 'made again'),         -- an erase takes a record's entries with the record
  ('sort_key_fill', 'made', 'made again'),    -- the place of a fill; it holds no record
  ('node_now', 'now', 'with its record'),     -- an erase takes the row with the record
  ('node_hand', 'now', 'with its record'),    -- an erase takes the rows with the record
  ('core_waits', 'work', 'with its transaction'),  -- the filing takes the row before its transaction ends
  ('consent_open', 'made', 'made again'),          -- an erase takes a person's rows with the person
  ('consent_used', 'work', 'after a term'),        -- uses older than eight days go
  ('run_due', 'made', 'made again'),               -- made from the automations and their runs
  ('run_stream', 'now', 'never'),                  -- the stream a brain was last restored on
  ('life_count', 'made', 'made again'),
  ('life_day', 'made', 'after a term'),
  ('life_delta', 'work', 'after a term'),
  ('change_in', 'work', 'after a term'),       -- taken by the sequencer
  ('change', 'made', 'after a term'),          -- a day's piece goes once every reader is past it
  ('change_default', 'made', 'after a term'),  -- stays empty while the pieces are made ahead
  ('change_top', 'now', 'never'),              -- the last position given
  ('event_in', 'made', 'after a term'),        -- let go after events_keep_days
  ('queue_item', 'made', 'made again'),        -- made from the queue's facts
  ('receipt', 'work', 'after a term'),         -- let go after answers_keep_days; an erase takes the answers of the record
  ('receipt_fill', 'now', 'never'),            -- the place of a fill; it holds no record
  ('sight_mark', 'made', 'made again'),        -- an erase makes a record's rows again from the facts it leaves
  ('right_end', 'made', 'made again'),         -- an erase makes a record's rows again from the facts it leaves
  ('clock_place', 'now', 'never'),             -- where the lapse clock stands; it holds no record
  ('rights_fill', 'now', 'never'),             -- the place of a fill; it holds no record
  ('rights_fill_half', 'made', 'made again'),  -- halves read from the facts that wait for their pair, taken once paired
  ('rights_check', 'now', 'never')             -- the cursor of the compare; it holds no record
  ) t(name, class, ends) $$;
