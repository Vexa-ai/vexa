-- A filing never outlives the right it was made with. When a writer loses the last route to change a node, the links it wrote on that
-- node (an `in` link out of it, a grant on it) end in the same transaction.
--   at once    the writer's change link or membership ends, a change grant of its group ends, a change grant on a container ends
--   the clock  a grant reaches its end time: the worker's clock writes the lapse and then ends them (core_lapse_due, records/ends.sql)
--   later      a node taken out of a shared container, a membership broken more than one group up:
--              core_filing_check counts these and core_filing_repair ends them
SET ROLE core_owner;

CREATE TABLE core_sweeping (xid xid8 PRIMARY KEY);      -- the mark of a sweep that no trigger started, for one transaction (owner only)
-- Ends the links X wrote on node n, unless X may change n without them, or n would lose a change link it needs: then nothing. It is tried in a
-- subtransaction. The caller has set core.sweep.
CREATE FUNCTION core_sweep_node(x uuid, n uuid) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me text := current_setting('core.caller', true); k int;
        actor text := coalesce(nullif(current_setting('core.caller', true), ''), public.core_operator()::text, x::text);   -- no caller: the owner's repair, recorded as the operator
BEGIN
  PERFORM set_config('core.caller', actor, true);
  DELETE FROM public.link l WHERE l.by = x AND ((l.kind = 5 AND l.src = n) OR (l.kind IN (2, 3) AND l.dst = n));
  GET DIAGNOSTICS k = ROW_COUNT;
  PERFORM set_config('core.caller', x::text, true);
  IF public.core_may_change_kept(n) THEN RAISE EXCEPTION 'keep' USING ERRCODE = 'VX099'; END IF;   -- X still reaches n, its end aside: undo
  PERFORM set_config('core.caller', coalesce(me, ''), true);
  RETURN k;
EXCEPTION WHEN OTHERS THEN PERFORM set_config('core.caller', coalesce(me, ''), true); RETURN 0;    -- kept: still reached, or the last change right of n
END$$;

-- Ends the links X wrote on nodes X can no longer change, never those on X's own creations.
CREATE FUNCTION core_sweep(x uuid) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n uuid; ended int := 0;
BEGIN
  IF x IS NULL THEN RETURN 0; END IF;
  PERFORM set_config('core.sweep', '1', true);
  FOR n IN SELECT DISTINCT CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END FROM public.link l
            WHERE l.by = x AND l.kind IN (2, 3, 5) AND NOT (l.kind IN (2, 3) AND l.src = l.dst)
              AND NOT EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END AND c.holder = x) LOOP
    ended := ended + public.core_sweep_node(x, n);
  END LOOP;
  PERFORM set_config('core.sweep', '', true);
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

-- Goes on for about ms milliseconds; true when something is left. It has the lock of the filings (7005) meanwhile, as an end by hand; when the caller
-- has written already it does not wait for that lock (wait: false), for whoever has it may wait for what the caller wrote.
CREATE FUNCTION core_lapse_sweep(ms numeric, wait boolean) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); q record; r record; ns uuid[]; full_time boolean := false;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.lapse_sweep) THEN RETURN false; END IF;
  IF wait THEN PERFORM pg_advisory_xact_lock(7005);
  ELSIF NOT pg_try_advisory_xact_lock(7005) THEN RETURN true; END IF;
  t0 := clock_timestamp();
  INSERT INTO public.core_sweeping VALUES (pg_current_xact_id()) ON CONFLICT DO NOTHING;
  PERFORM set_config('core.sweep', '1', true);
  <<rights>>
  FOR q IN SELECT s.src, s.dst, s.node, s.writer FROM public.lapse_sweep s ORDER BY s.at, s.src, s.dst LOOP
    LOOP
      ns := ARRAY(SELECT x.n FROM (SELECT q.dst AS n UNION SELECT c.node FROM public.closure c WHERE c.anc = q.dst AND c.kind = 5) x
                   WHERE q.node IS NULL OR x.n >= q.node ORDER BY x.n LIMIT 200);
      FOR r IN SELECT DISTINCT l.n, l.w FROM (SELECT i.src AS n, i.by AS w FROM public.link i WHERE i.src = ANY (ns) AND i.kind = 5
                                              UNION ALL SELECT g.dst, g.by FROM public.link g WHERE g.dst = ANY (ns) AND g.kind IN (2, 3) AND g.src <> g.dst) l
                WHERE (l.w = q.src OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = l.w AND c.kind = 1 AND c.anc = q.src))
                  AND NOT EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = l.n AND k.holder = l.w)
                  AND (q.node IS NULL OR l.n > q.node OR q.writer IS NULL OR l.w > q.writer)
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
  PERFORM set_config('core.sweep', '', true);
  DELETE FROM public.core_sweeping WHERE xid = pg_current_xact_id();
  RETURN full_time;
END$$;

CREATE FUNCTION link_sweep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE m uuid;
BEGIN
  IF current_setting('core.sweep', true) = '1' THEN RETURN NULL; END IF;     -- the sweep's own deletions start no sweep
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
  PERFORM public.core_sweep(OLD.src);
  -- of its members only those with something to sweep, by core_sweep's own question: a group may have very many who wrote nothing
  FOR m IN SELECT c.node FROM public.closure c WHERE c.kind = 1 AND c.anc = OLD.src
              AND EXISTS (SELECT 1 FROM public.link l
                           WHERE l.by = c.node AND l.kind IN (2, 3, 5) AND NOT (l.kind IN (2, 3) AND l.src = l.dst)
                             AND NOT EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END AND k.holder = c.node))
  LOOP PERFORM public.core_sweep(m); END LOOP;
  RETURN NULL;
END$$;
CREATE TRIGGER link_sweep_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (1, 3)) EXECUTE FUNCTION link_sweep();
CREATE TRIGGER link_sweep_u AFTER UPDATE OF until ON link FOR EACH ROW WHEN (OLD.kind = 3) EXECUTE FUNCTION link_sweep();

-- ---- Sight given through a permission
-- A person who permits a connection to act for them (a record of kind Grant) sees what the permission is on: a see link from the person's own
-- group, until the permission's own end, with a mark on the record: a fact of source grant-sight that names the group and the permission.
-- When the permission ends sooner (its record is ended, or a fact says it is revoked or expired) the link ends in the same transaction, so no
-- read ever finds the sight without the permission. A link without the mark, or written by another hand than the mark, is not touched.
-- The marks are few, one or two for each such link, and are read by their kind (fact_kind_node): an index of their own would have to read the
-- whole table of facts once to be made.
CREATE FUNCTION core_sight_end(permission uuid) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE m record; n integer := 0; k integer; was text := current_setting('core.sweep', true);
BEGIN
  IF public.core_rights_read_rows() THEN                   -- the rows hold each writer's newest mark: those that name this permission
    PERFORM set_config('core.sweep', '1', true);
    DELETE FROM public.link l USING public.sight_mark s
     WHERE s.grant_id = permission AND NOT s.dropped AND l.src = s.grp AND l.dst = s.node AND l.kind = 2 AND l.by = s.writer;
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM set_config('core.sweep', coalesce(was, ''), true);
    RETURN n;
  END IF;
  FOR m IN SELECT DISTINCT f.node, f.body->>'group' AS grp, f.by AS writer FROM public.fact f
            WHERE f.body->>'kind' = 'grant-sight' AND f.source = 'grant-sight' AND f.body->>'grant' = permission::text AND pg_input_is_valid(f.body->>'group', 'uuid') ORDER BY 1, 2, 3 LOOP
    PERFORM set_config('core.sweep', '1', true);
    DELETE FROM public.link l USING LATERAL (                -- only while the newest mark of the link's writer still names this permission
        SELECT x.by, x.body FROM public.fact x WHERE x.node = m.node AND x.body->>'kind' = 'grant-sight' AND x.source = 'grant-sight' AND x.body->>'group' = m.grp AND x.by = m.writer
         ORDER BY x.at DESC, x.id DESC LIMIT 1) t
     WHERE l.src = m.grp::uuid AND l.dst = m.node AND l.kind = 2 AND l.by = t.by AND t.body->>'grant' = permission::text AND NOT t.body ? 'dropped';
    GET DIAGNOSTICS k = ROW_COUNT; n := n + k;
    PERFORM set_config('core.sweep', coalesce(was, ''), true);
  END LOOP;
  RETURN n;
END$$;
-- Whether n is a permission: its kind says so, now or in an earlier revision, or a permission's own fact stands on it. A record that is none
-- is ended without a read of the marks. An earlier body is parsed only when its text has the word, or a character written as its code. The record of an edit
-- names no kind, and an index has the kind: without that every fact of an ended record is read, each run of an automation too.
CREATE FUNCTION core_is_permission(n uuid) RETURNS boolean LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE was boolean;
BEGIN
  IF public.core_rights_read_rows() AND public.core_now_filled() THEN   -- an earlier revision's kind, kept by the record's state row
    SELECT w.was_permission INTO was FROM public.node_now w WHERE w.node = n;
  END IF;
  RETURN coalesce(public.core_kind_of(n) = 'Grant', false)
      OR EXISTS (SELECT 1 FROM public.fact f WHERE f.node = n AND f.body->>'kind' = 'grant')
      OR CASE WHEN was IS NOT NULL THEN was           -- no state row: the earlier texts are read, as before
              ELSE EXISTS (SELECT 1 FROM public.fact f WHERE f.node = n AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.edit'
                    AND CASE WHEN f.body->>'prev' LIKE '%Grant%' OR strpos(f.body->>'prev', chr(92) || 'u') > 0
                             THEN public.b2_json(f.body->>'prev')->>'kind' = 'Grant' ELSE false END) END;
END$$;
CREATE FUNCTION permission_over() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_is_permission(NEW.node) THEN PERFORM public.core_sight_end(NEW.node); END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER permission_ended AFTER INSERT ON node_end FOR EACH ROW EXECUTE FUNCTION permission_over();
CREATE TRIGGER permission_revoked AFTER INSERT ON fact FOR EACH ROW
  WHEN (NEW.body->>'kind' = 'grant' AND NEW.body->>'state' IN ('revoked', 'expired')) EXECUTE FUNCTION permission_over();

-- Permissions that are over while sight given through them still stands: a brain has them from before their end took the sight with it. It
-- starts from the marks, so it finds those of a connection that no package declares any more, and takes only what core_sight_end would end.
CREATE FUNCTION core_sight_left() RETURNS TABLE (permission uuid) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_rights_read_rows() THEN
    RETURN QUERY SELECT DISTINCT m.grant_id FROM public.sight_mark m
     WHERE NOT m.dropped AND m.grant_id IS NOT NULL
       AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = m.grp AND l.dst = m.node AND l.kind = 2 AND l.by = m.writer
                      AND (l.until IS NULL OR l.until > now()))
       AND (EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = m.grant_id)
            OR EXISTS (SELECT 1 FROM public.fact r WHERE r.node = m.grant_id AND r.body->>'kind' = 'grant' AND r.body->>'state' IN ('revoked', 'expired')))
       AND public.core_is_permission(m.grant_id);
    RETURN;
  END IF;
  RETURN QUERY SELECT DISTINCT p.id FROM (SELECT DISTINCT f.node, f.body->>'group' AS grp, f.by AS writer FROM public.fact f
                              WHERE f.body->>'kind' = 'grant-sight' AND f.source = 'grant-sight') m
   CROSS JOIN LATERAL (SELECT x.body FROM public.fact x WHERE x.node = m.node AND x.body->>'kind' = 'grant-sight' AND x.source = 'grant-sight'
                          AND x.body->>'group' = m.grp AND x.by = m.writer ORDER BY x.at DESC, x.id DESC LIMIT 1) t       -- the writer's newest mark
   CROSS JOIN LATERAL (SELECT CASE WHEN pg_input_is_valid(t.body->>'grant', 'uuid') THEN (t.body->>'grant')::uuid END AS id,
                              CASE WHEN pg_input_is_valid(m.grp, 'uuid') THEN m.grp::uuid END AS grp) p
   WHERE NOT t.body ? 'dropped'
     AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = p.grp AND l.dst = m.node AND l.kind = 2 AND l.by = m.writer
                    AND (l.until IS NULL OR l.until > now()))                                                  -- one whose time is up gives no sight
     AND (EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = p.id)
          OR EXISTS (SELECT 1 FROM public.fact r WHERE r.node = p.id AND r.body->>'kind' = 'grant' AND r.body->>'state' IN ('revoked', 'expired')))
     AND public.core_is_permission(p.id);
END$$;
-- Ends that sight. -> how many links it ended. Nothing calls it: it takes sight away from people who have it, so whoever runs this brain
-- decides, after the count.
CREATE FUNCTION core_sight_left_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE p uuid; t bigint := 0; me text := current_setting('core.caller', true);
BEGIN
  INSERT INTO public.core_sweeping VALUES (pg_current_xact_id()) ON CONFLICT DO NOTHING;
  PERFORM set_config('core.caller', coalesce(nullif(me, ''), public.core_operator()::text), true);
  FOR p IN SELECT s.permission FROM public.core_sight_left() s LOOP t := t + public.core_sight_end(p); END LOOP;
  PERFORM set_config('core.caller', coalesce(me, ''), true);
  DELETE FROM public.core_sweeping WHERE xid = pg_current_xact_id();
  RETURN t;
END$$;

-- ---- What the moment cannot decide
-- core_may_change for a named person. It only reads; it never sets the caller.
CREATE FUNCTION core_changes_as(w uuid, x uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.link a
    WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
      AND a.kind = 3
      AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT w UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = w AND c.kind = 1
                                              UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid))
      AND (a.until IS NULL OR a.until > now()))
$$;

-- (writer, node): the writer wrote a filing or a grant on a node it did not create and, those links set aside, cannot change: no live change
-- grant there written by someone else, and no filing by someone else into a container it may change. The sweep's own answer, without writing.
-- What an erased maker wrote on the node it made is left out: whoever has the maker's place now stands behind it (records/erase.sql).
CREATE FUNCTION core_filing_stale() RETURNS TABLE (writer uuid, node uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT q.w, q.n FROM (SELECT DISTINCT l.by AS w, CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END AS n FROM public.link l
            WHERE l.kind IN (2, 3, 5) AND NOT (l.kind IN (2, 3) AND l.src = l.dst)
              AND NOT EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END AND c.holder = l.by)
              AND NOT (EXISTS (SELECT 1 FROM public.fact e WHERE e.node = l.by AND e.source = 'erase' AND e.body->>'op' = 'erase')
                       AND EXISTS (SELECT 1 FROM public.fact m WHERE m.node = CASE WHEN l.kind = 5 THEN l.src ELSE l.dst END AND m.by = l.by
                                      AND m.source = 'core' AND m.body->>'op' = 'node.create'))) q
   WHERE NOT EXISTS (SELECT 1 FROM public.link a WHERE a.dst = q.n AND a.kind = 3 AND a.by <> q.w AND (a.until IS NULL OR a.until > now())
                        AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT q.w UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = q.w AND c.kind = 1
                                                                UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid)))
     AND NOT EXISTS (SELECT 1 FROM public.link i WHERE i.src = q.n AND i.kind = 5 AND i.by <> q.w AND (i.until IS NULL OR i.until > now())
                        AND public.core_changes_as(q.w, i.dst))
$$;

-- Groups filed in a collection by older code; no write makes one now (core_laws).
CREATE FUNCTION core_filed_groups() RETURNS TABLE (src uuid, dst uuid, wrote uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.src, l.dst, l.by FROM public.link l JOIN public.node n ON n.id = l.src
   WHERE l.kind = 5 AND n.body LIKE '%"Group"%' AND CASE WHEN pg_input_is_valid(n.body, 'jsonb') THEN n.body::jsonb->>'kind' END = 'Group'
$$;

CREATE FUNCTION core_filing_check() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT (SELECT count(*) FROM public.core_filing_stale()) + (SELECT count(*) FROM public.core_filed_groups()) $$;

-- Ends what the check counts. Each pass can uncover the next level (a container swept frees the filings of what it held), so it runs until a
-- pass ends nothing. A change link a node needs stays, and stays counted.
CREATE FUNCTION core_filing_repair() RETURNS int LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE w uuid; r record; t int := 0; k int; me text := current_setting('core.caller', true);
BEGIN
  INSERT INTO public.core_sweeping VALUES (pg_current_xact_id()) ON CONFLICT DO NOTHING;
  LOOP
    k := 0;
    FOR w IN SELECT DISTINCT writer FROM public.core_filing_stale() LOOP k := k + public.core_sweep(w); END LOOP;
    t := t + k; EXIT WHEN k = 0;
  END LOOP;
  PERFORM set_config('core.sweep', '1', true);
  FOR r IN SELECT * FROM public.core_filed_groups() LOOP
    PERFORM set_config('core.caller', coalesce(nullif(me, ''), public.core_operator()::text, r.wrote::text), true);
    DELETE FROM public.link l WHERE l.src = r.src AND l.dst = r.dst AND l.kind = 5; t := t + 1;
  END LOOP;
  PERFORM set_config('core.sweep', '', true); PERFORM set_config('core.caller', coalesce(me, ''), true);
  DELETE FROM public.core_sweeping WHERE xid = pg_current_xact_id();
  RETURN t;
END$$;

-- ---- What a right with an end time left behind
-- (writer, node): of the stale filings and grants above, those a change right that ran out on the node stood behind.
CREATE FUNCTION core_lapse_left() RETURNS TABLE (writer uuid, node uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.writer, s.node FROM public.core_filing_stale() s
   WHERE EXISTS (SELECT 1 FROM public.link a WHERE a.kind = 3 AND a.until <= now()
                    AND a.dst = ANY (ARRAY[s.node] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = s.node AND c.kind = 5))
                    AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT s.writer UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = s.writer AND c.kind = 1)))
$$;

-- Rights somebody gave until a time, which their holder, or a member of a holder that is a group, then moved to a later time or to none, with that
-- given time. Whoever may change the record for good without the right is left out. Read from the change record: the two halves of an act carry
-- one pair number.
CREATE FUNCTION core_lapse_moved() RETURNS TABLE (src uuid, dst uuid, kind smallint, given timestamptz) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT m.src, m.dst, m.kind, min(g.until) FROM (
      SELECT DISTINCT l.src, l.dst, l.kind, l.until, u.by AS mover FROM public.fact u
        JOIN public.link l ON l.src = u.node AND l.kind = (u.body->>'kind')::smallint AND l.kind IN (2, 3) AND l.by <> u.by
        JOIN public.fact d ON d.node = l.dst AND d.source = 'core' AND d.body->>'lid' = u.body->>'lid' AND d.body->>'side' = 'dst'
       WHERE u.source = 'core' AND u.body->>'op' = 'link.until' AND u.body->>'side' = 'src'
         AND (u.by = u.node OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = u.by AND c.kind = 1 AND c.anc = u.node))) m
   CROSS JOIN LATERAL (
      SELECT (d.body->>'until')::timestamptz AS until FROM public.fact d
        JOIN public.fact u ON u.node = m.src AND u.source = 'core' AND u.body->>'lid' = d.body->>'lid' AND u.body->>'side' = 'src'
       WHERE d.node = m.dst AND d.source = 'core' AND d.body->>'side' = 'dst' AND d.body->>'kind' = m.kind::text
         AND (d.body->>'op' = 'link.add' OR (d.body->>'op' = 'link.until' AND d.by IS DISTINCT FROM public.core_worker())) AND d.by <> m.mover
       ORDER BY d.id DESC LIMIT 1) g
   WHERE g.until IS NOT NULL AND (m.until IS NULL OR m.until > g.until) AND NOT public.core_changes_apart(m.mover, m.src, m.kind, m.dst)
   GROUP BY m.src, m.dst, m.kind
$$;

-- How many there are: a number to look at, not a fault. A brain has them from before rights ended this way, and for the moment until the worker's
-- clock has run.
CREATE FUNCTION core_lapse_count() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT (SELECT count(*) FROM public.core_lapse_left()) + (SELECT count(*) FROM public.core_lapse_moved()) $$;

-- Puts each moved end back to the time that was given, then ends what the rights that ran out left behind. An end put back uncovers what was
-- made under it, which the count could not see before, so it runs until a pass changes nothing. Nothing calls it: it takes sight away from
-- people who have it, so whoever runs this brain decides, after the count. A change link a node needs stays, and stays counted.
CREATE FUNCTION core_lapse_repair() RETURNS int LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; t int := 0; k int; me text := current_setting('core.caller', true);
BEGIN
  PERFORM pg_advisory_xact_lock(7005);
  INSERT INTO public.core_sweeping VALUES (pg_current_xact_id()) ON CONFLICT DO NOTHING;
  PERFORM set_config('core.sweep', '1', true);
  PERFORM set_config('core.caller', coalesce(nullif(me, ''), public.core_operator()::text), true);
  LOOP
    k := 0;
    FOR r IN SELECT * FROM public.core_lapse_moved() LOOP
      BEGIN
        UPDATE public.link l SET until = r.given WHERE l.src = r.src AND l.dst = r.dst AND l.kind = r.kind; k := k + 1;
      EXCEPTION WHEN check_violation THEN NULL;                             -- the last change link of the node
      END;
    END LOOP;
    FOR r IN SELECT * FROM public.core_lapse_left() LOOP k := k + public.core_sweep_node(r.writer, r.node); END LOOP;
    t := t + k; EXIT WHEN k = 0;
  END LOOP;
  PERFORM set_config('core.sweep', '', true); PERFORM set_config('core.caller', coalesce(me, ''), true);
  DELETE FROM public.core_sweeping WHERE xid = pg_current_xact_id();
  RETURN t;
END$$;

-- ---- Containers
-- `in` links that break the container rule: a person or a group filed in a collection.
CREATE FUNCTION core_containment_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.link l WHERE l.kind = 5
     AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src) OR EXISTS (SELECT 1 FROM public.link m WHERE m.dst = l.src AND m.kind = 1))
$$;

-- Ends them: they would hand the container's editors rights over people. Returns how many.
CREATE FUNCTION core_containment_repair() RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
  PERFORM set_config('core.caller', coalesce(public.core_operator(), '00000000-0000-0000-0000-000000000001')::text, true);   -- the act is the operator's
  ALTER TABLE public.link DISABLE TRIGGER link_rights;
  DELETE FROM public.link l WHERE l.kind = 5
     AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = l.src) OR EXISTS (SELECT 1 FROM public.link m WHERE m.dst = l.src AND m.kind = 1));
  GET DIAGNOSTICS n = ROW_COUNT;
  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  RETURN n;
END$$;
