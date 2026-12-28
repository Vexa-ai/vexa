-- A filing never outlives the right it was made with. When a writer loses the last route to change a node, the links it wrote on that
-- node (an `in` link out of it, a grant on it) end in the same transaction.
--   at once    the writer's change link or membership ends, a change grant of its group ends, a change grant on a container ends
--   the clock  a grant reaches its end time: the worker's clock writes the lapse and then ends them (core_lapse_due, records/ends.sql)
--   later      a node taken out of a shared container, a membership broken more than one group up:
--              core_filing_check counts these and core_filing_repair ends them
SET ROLE core_owner;

-- The mark of the core's own sweep, one row for its transaction. Only the owner writes it, so no login can pretend to be a sweep: while it
-- stands, an end is not asked of the caller's rights (access/guard.sql) and an ended link starts no sweep of its own.
CREATE TABLE core_sweeping (xid xid8 PRIMARY KEY);
-- -> true when this call put the mark up; give that back to core_sweep_end, which takes it down only then.
CREATE FUNCTION core_sweep_begin() RETURNS boolean LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.core_sweeping VALUES (pg_current_xact_id()) ON CONFLICT DO NOTHING;
  RETURN FOUND;
END$$;
CREATE FUNCTION core_sweep_end(opened boolean) RETURNS void LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  DELETE FROM public.core_sweeping WHERE opened AND xid = pg_current_xact_id() $$;
CREATE FUNCTION core_sweeping_now() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_sweeping WHERE xid = pg_current_xact_id()) $$;
REVOKE ALL ON FUNCTION core_sweep_begin(), core_sweep_end(boolean), core_sweeping_now() FROM PUBLIC;

-- ---- Whose hand is on another's record
-- One row for each writer and record the writer did not make on which it wrote a see or change grant (not a record's grant to itself) or
-- filed it in a collection: what a sweep of that writer reads, and nothing else. Kept by triggers on link and on core_creator, in the
-- transaction that writes them; made again whole by core_hand_rebuild and counted against the links by core_hand_check.
CREATE TABLE hand (writer uuid NOT NULL, node uuid NOT NULL, PRIMARY KEY (writer, node));
ALTER TABLE hand ENABLE ROW LEVEL SECURITY;
ALTER TABLE hand FORCE ROW LEVEL SECURITY;
REVOKE ALL ON hand FROM PUBLIC;

-- The record a link is on, for a sweep: what is filed for a filing, the target for a grant; NULL for any other link.
CREATE FUNCTION core_hand_node(l public.link) RETURNS uuid LANGUAGE sql IMMUTABLE AS $$   -- no SET: inlined
  SELECT CASE WHEN l.kind = 5 THEN l.src WHEN l.kind IN (2, 3) AND l.src <> l.dst THEN l.dst END $$;

-- What the links say of record n: the writers with a hand on it, its maker left out.
CREATE FUNCTION core_hand_of(n uuid) RETURNS SETOF public.hand LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT l.by, n FROM public.link l
   WHERE ((l.kind = 5 AND l.src = n) OR (l.kind IN (2, 3) AND l.dst = n)) AND public.core_hand_node(l) = n   -- probes by n, then the one rule
     AND NOT EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = n AND c.holder = l.by) $$;

CREATE FUNCTION core_hand_redo(ns uuid[]) RETURNS void LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  DELETE FROM public.hand WHERE node = ANY (ns);
  INSERT INTO public.hand SELECT h.* FROM unnest(ns) x(n), LATERAL public.core_hand_of(x.n) h ON CONFLICT DO NOTHING;
$$;

-- A link added adds its writer's row; a link gone takes the row when no other link of that writer is left on the record, asked of the
-- record's own links (COALESCE(l.by, l.by): the pin that keeps the planner off the writer's index, which reads all the writer ever wrote).
CREATE FUNCTION link_hand() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g record;
BEGIN
  IF TG_OP IN ('INSERT', 'UPDATE') THEN
    INSERT INTO public.hand SELECT DISTINCT l.by, public.core_hand_node(l) FROM born l
     WHERE public.core_hand_node(l) IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = public.core_hand_node(l) AND c.holder = l.by)
    ON CONFLICT DO NOTHING;
  END IF;
  IF TG_OP IN ('DELETE', 'UPDATE') THEN
    FOR g IN SELECT DISTINCT l.by AS w, public.core_hand_node(l) AS n FROM gone l WHERE public.core_hand_node(l) IS NOT NULL LOOP
      DELETE FROM public.hand h WHERE h.writer = g.w AND h.node = g.n                 -- one probe of the key for each row gone
       AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = g.n AND l.kind = 5 AND COALESCE(l.by, l.by) = g.w)
       AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = g.n AND l.kind IN (2, 3) AND l.src <> g.n AND COALESCE(l.by, l.by) = g.w);
    END LOOP;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_hand_i AFTER INSERT ON link REFERENCING NEW TABLE AS born FOR EACH STATEMENT EXECUTE FUNCTION link_hand();
CREATE TRIGGER link_hand_d AFTER DELETE ON link REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION link_hand();
CREATE TRIGGER link_hand_u AFTER UPDATE ON link REFERENCING OLD TABLE AS gone NEW TABLE AS born FOR EACH STATEMENT EXECUTE FUNCTION link_hand();

-- A new record's maker loses the row its first change link made: one probe of the key, for each record made. A maker handed on (an
-- erase) has its records' rows made again.
CREATE FUNCTION creator_hand_made() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.hand WHERE writer = NEW.holder AND node = NEW.node;
  RETURN NULL;
END$$;
CREATE FUNCTION creator_hand() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN
    PERFORM public.core_hand_redo(ARRAY(SELECT node FROM born));
  ELSE
    PERFORM public.core_hand_redo(ARRAY(SELECT node FROM gone));
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER core_creator_hand_i AFTER INSERT ON core_creator FOR EACH ROW EXECUTE FUNCTION creator_hand_made();
CREATE TRIGGER core_creator_hand_u AFTER UPDATE ON core_creator REFERENCING OLD TABLE AS gone NEW TABLE AS born FOR EACH STATEMENT EXECUTE FUNCTION creator_hand();
CREATE TRIGGER core_creator_hand_d AFTER DELETE ON core_creator REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION creator_hand();

CREATE FUNCTION core_hand_from_links() RETURNS SETOF public.hand LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT l.by, public.core_hand_node(l) FROM public.link l
   WHERE public.core_hand_node(l) IS NOT NULL
     AND NOT EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = public.core_hand_node(l) AND c.holder = l.by) $$;
-- How many rows differ from what the links make.
CREATE FUNCTION core_hand_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH r AS MATERIALIZED (SELECT * FROM public.core_hand_from_links()), s AS MATERIALIZED (SELECT * FROM public.hand)
  SELECT (SELECT count(*) FROM (SELECT * FROM s EXCEPT SELECT * FROM r) x) + (SELECT count(*) FROM (SELECT * FROM r EXCEPT SELECT * FROM s) y) $$;
-- Made again whole. Called only by core_made_rebuild, which refuses while anybody else is connected: no lock is needed. -> how many
-- rows differed before
CREATE FUNCTION core_hand_rebuild() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  c := public.core_hand_check();
  DELETE FROM public.hand; INSERT INTO public.hand SELECT * FROM public.core_hand_from_links();
  RETURN c;
END$$;
-- Ends the links X wrote on node n, unless X may change n without them, or n would lose a change link it needs: then nothing. It is tried in a
-- subtransaction. The caller has put up the sweep's mark.
CREATE FUNCTION core_sweep_node(x uuid, n uuid) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me text := current_setting('core.caller', true); k int; why text;
        actor text := coalesce(nullif(current_setting('core.caller', true), ''), public.core_operator()::text, x::text);   -- no caller: the owner's repair, recorded as the operator
BEGIN
  PERFORM set_config('core.caller', actor, true);
  DELETE FROM public.link l WHERE l.by = x AND ((l.kind = 5 AND l.src = n) OR (l.kind IN (2, 3) AND l.dst = n));
  GET DIAGNOSTICS k = ROW_COUNT;
  PERFORM set_config('core.caller', x::text, true);
  IF public.core_may_change_kept(n) THEN RAISE EXCEPTION 'keep' USING ERRCODE = 'VX099'; END IF;   -- X still reaches n, its end aside: undo
  PERFORM set_config('core.caller', coalesce(me, ''), true);
  RETURN k;
EXCEPTION
  WHEN SQLSTATE 'VX099' THEN PERFORM set_config('core.caller', coalesce(me, ''), true); RETURN 0;          -- kept: X still reaches n
  WHEN check_violation THEN                                                                                 -- kept: n's last change right
    GET STACKED DIAGNOSTICS why = CONSTRAINT_NAME;
    IF why IS DISTINCT FROM 'last_change' THEN RAISE; END IF;                                               -- any other refusal is raised
    PERFORM set_config('core.caller', coalesce(me, ''), true); RETURN 0;
END$$;

-- Ends the links X wrote on nodes X can no longer change, never those on X's own creations.
CREATE FUNCTION core_sweep(x uuid) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n uuid; ended int := 0; opened boolean;
BEGIN
  -- nothing written by x: nothing to sweep, and no mark is put up (a mark put up and taken down for each of many rows in one transaction
  -- leaves a dead row of the same key each time, which every next mark then reads)
  IF x IS NULL OR NOT EXISTS (SELECT 1 FROM public.hand h WHERE h.writer = x) THEN RETURN 0; END IF;
  opened := public.core_sweep_begin();
  FOR n IN SELECT h.node FROM public.hand h WHERE h.writer = x ORDER BY 1 LOOP
    ended := ended + public.core_sweep_node(x, n);
  END LOOP;
  PERFORM public.core_sweep_end(opened);
  RETURN ended;
END$$;

-- The same for change rights the clock ended. Each is noted here with its record, and the worker's clock goes on with them a little at a time: only
-- the record of the right and what is filed in it are looked at, and only what the holder, or a member of a holder that is a group, wrote there.
-- The place is kept after each, so a right on a large collection holds nobody up, and its end is on the record before the first of them.
CREATE TABLE lapse_sweep (
  src    uuid NOT NULL,                    -- who held the right
  dst    uuid NOT NULL,                    -- the record it was on
  at     timestamptz NOT NULL DEFAULT now(),
  node   uuid,                             -- the last record looked at, and the last writer on it
  writer uuid,
  PRIMARY KEY (src, dst)
);
ALTER TABLE lapse_sweep ENABLE ROW LEVEL SECURITY;
 ALTER TABLE lapse_sweep FORCE ROW LEVEL SECURITY;   -- owner only

-- (node, writer) for a change right of holder that ended on the records ns: a filing or grant on one of them written by the holder, or by a
-- member of a holder that is a group, on a record it did not make. Only these can have lost their route with that one right.
CREATE FUNCTION core_right_hand(holder uuid, ns uuid[]) RETURNS TABLE (n uuid, w uuid) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT l.n, l.w FROM (SELECT i.src AS n, i.by AS w FROM public.link i WHERE i.src = ANY (ns) AND i.kind = 5
                                 UNION ALL SELECT g.dst, g.by FROM public.link g WHERE g.dst = ANY (ns) AND g.kind IN (2, 3) AND g.src <> g.dst) l
   WHERE (l.w = holder OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = l.w AND c.kind = 1 AND c.anc = holder))
     AND NOT EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = l.n AND k.holder = l.w) $$;

-- Goes on for about ms milliseconds; true when something is left. It has the lock of the filings (7005) meanwhile, as an end by hand; when the caller
-- has written already it does not wait for that lock (wait: false), for whoever has it may wait for what the caller wrote; otherwise it waits
-- at most 2 s for it, and leaves the rest to the next tick.
CREATE FUNCTION core_lapse_sweep(ms numeric, wait boolean) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
SET lock_timeout = '2s' AS $$
DECLARE t0 timestamptz := clock_timestamp(); q record; r record; ns uuid[]; full_time boolean := false; opened boolean;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.lapse_sweep) THEN RETURN false; END IF;
  IF wait THEN
    BEGIN PERFORM pg_advisory_xact_lock(7005);           -- waits at most the function's lock_timeout; then the next tick goes on
    EXCEPTION WHEN lock_not_available THEN RETURN true; END;
  ELSIF NOT pg_try_advisory_xact_lock(7005) THEN RETURN true; END IF;
  t0 := clock_timestamp();
  opened := public.core_sweep_begin();
  <<rights>>
  FOR q IN SELECT s.src, s.dst, s.node, s.writer FROM public.lapse_sweep s ORDER BY s.at, s.src, s.dst LOOP
    LOOP
      ns := ARRAY(SELECT x.n FROM (SELECT q.dst AS n UNION SELECT c.node FROM public.closure c WHERE c.anc = q.dst AND c.kind = 5) x
                   WHERE q.node IS NULL OR x.n >= q.node ORDER BY x.n LIMIT 200);
      FOR r IN SELECT l.n, l.w FROM public.core_right_hand(q.src, ns) l
                WHERE q.node IS NULL OR l.n > q.node OR q.writer IS NULL OR l.w > q.writer
                ORDER BY 1, 2 LOOP
        PERFORM public.core_sweep_node(r.w, r.n);
        IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN
          UPDATE public.lapse_sweep s SET node = r.n, writer = r.w WHERE s.src = q.src AND s.dst = q.dst;
          full_time := true; EXIT rights;
        END IF;
      END LOOP;
      IF cardinality(ns) < 200 THEN DELETE FROM public.lapse_sweep s WHERE s.src = q.src AND s.dst = q.dst; EXIT; END IF;
      q.node := ns[200]; q.writer := 'ffffffff-ffff-ffff-ffff-ffffffffffff';
      IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN
        UPDATE public.lapse_sweep s SET node = q.node, writer = q.writer WHERE s.src = q.src AND s.dst = q.dst;
        full_time := true; EXIT rights;
      END IF;
    END LOOP;
  END LOOP;
  PERFORM public.core_sweep_end(opened);
  RETURN full_time;
END$$;

CREATE FUNCTION link_sweep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE m uuid; r record; opened boolean;
BEGIN
  IF public.core_sweeping_now() THEN RETURN NULL; END IF;     -- the sweep's own deletions start no sweep
  IF current_setting('core.sweep', true) = '1' AND EXISTS (SELECT 1 FROM public.core_erasing e WHERE e.xid = pg_current_xact_id()) THEN
    RETURN NULL;                                              -- an erase sweeps once, after it has guarded every record again (erase/erase.sql)
  END IF;
  IF TG_OP = 'UPDATE' AND NOT (NEW.until IS NOT NULL AND NEW.until <= now()) THEN RETURN NULL; END IF;
  -- core_node_space_key drops the maker's own change on the node it just made (core.key_made names the node): no sweep, as nothing is
  -- lost but the route to that node, whose links the maker wrote as its creator (the sweep leaves those). core.key_made is only a
  -- hint; what is checked here makes the skip right whoever set it: the one losing change made the node, nothing is in it, and
  -- nobody else wrote a grant on it or a filing of it. Then this delete ends no route that a link anyone wrote stands on
  IF TG_OP = 'DELETE' AND OLD.kind = 3 AND current_setting('core.key_made', true) = OLD.dst::text
     AND EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = OLD.dst AND c.holder = OLD.src)
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind = 5)
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = OLD.dst AND l.kind IN (2, 3) AND l.by <> OLD.src)
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = OLD.dst AND l.kind = 5 AND l.by <> OLD.src) THEN RETURN NULL; END IF;
  IF OLD.kind = 3 THEN                                        -- a change right on one record: that record and what is filed in it
    opened := public.core_sweep_begin();
    FOR r IN SELECT h.n, h.w FROM public.core_right_hand(OLD.src, ARRAY[OLD.dst] || ARRAY(SELECT c.node FROM public.closure c
                                                                  WHERE c.anc = OLD.dst AND c.kind = 5)) h ORDER BY 1, 2
    LOOP PERFORM public.core_sweep_node(r.w, r.n); END LOOP;
    PERFORM public.core_sweep_end(opened);
    RETURN NULL;
  END IF;
  PERFORM public.core_sweep(OLD.src);                         -- a membership: every right of the group, so all the member wrote
  -- of its members only those with something to sweep, by core_sweep's own question: a group may have very many who wrote nothing
  FOR m IN SELECT c.node FROM public.closure c WHERE c.kind = 1 AND c.anc = OLD.src
              AND EXISTS (SELECT 1 FROM public.hand h WHERE h.writer = c.node)
  LOOP PERFORM public.core_sweep(m); END LOOP;
  RETURN NULL;
END$$;
CREATE TRIGGER link_sweep_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (1, 3)) EXECUTE FUNCTION link_sweep();
CREATE TRIGGER link_sweep_u AFTER UPDATE OF until ON link FOR EACH ROW WHEN (OLD.kind = 3) EXECUTE FUNCTION link_sweep();

-- ---- What the moment cannot decide
-- core_may_change for a named person. It only reads; it never sets the caller.
CREATE FUNCTION core_changes_as(w uuid, x uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.link a
    WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
      AND a.kind = 3
      AND COALESCE(a.src, a.src) = ANY (public.core_side(w))
      AND (a.until IS NULL OR a.until > now()))
$$;

-- (writer, node): the writer wrote a filing or a grant on a node it did not create and, those links set aside, cannot change: no live change
-- grant there written by someone else, and no filing by someone else into a container it may change. The sweep's own answer, without writing.
-- What an erased maker wrote on the node it made is left out: whoever has the maker's place now stands behind it (erase/erase.sql).
CREATE FUNCTION core_filing_stale() RETURNS TABLE (writer uuid, node uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT q.w, q.n FROM (SELECT h.writer AS w, h.node AS n FROM public.hand h             -- hand: exactly those links, makers left out
            WHERE NOT (public.core_erased(h.writer)
                       AND EXISTS (SELECT 1 FROM public.fact m WHERE m.node = h.node AND m.by = h.writer
                                      AND m.source = 'core' AND m.body->>'op' = 'node.create'))) q
   WHERE NOT EXISTS (SELECT 1 FROM public.link a WHERE a.dst = q.n AND a.kind = 3 AND a.by <> q.w AND (a.until IS NULL OR a.until > now())
                        AND COALESCE(a.src, a.src) = ANY (public.core_side(q.w)))
     AND NOT EXISTS (SELECT 1 FROM public.link i WHERE i.src = q.n AND i.kind = 5 AND i.by <> q.w AND (i.until IS NULL OR i.until > now())
                        AND public.core_changes_as(q.w, i.dst))
$$;

CREATE FUNCTION core_filing_check() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_filing_stale() $$;

-- Ends what the check counts. Each pass can uncover the next level (a container swept frees the filings of what it held), so it runs until a
-- pass ends nothing. A change link a node needs stays, and stays counted.
CREATE FUNCTION core_filing_repair() RETURNS int LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE w uuid; t int := 0; k int; opened boolean := public.core_sweep_begin();
BEGIN
  LOOP
    k := 0;
    FOR w IN SELECT DISTINCT writer FROM public.core_filing_stale() LOOP k := k + public.core_sweep(w); END LOOP;
    t := t + k; EXIT WHEN k = 0;
  END LOOP;
  PERFORM public.core_sweep_end(opened);
  RETURN t;
END$$;
