-- What         the readers of a right's end, of the lapse clock and of sight marks may read the rows of rights in force, behind the setting
--              rights_read_rows, off; the clock marks a lapse of everybody's grant as such; the drain runs the fill and the compare in pieces
-- Rows         none is written, changed or deleted. Nothing reads the rows until core_setting holds rights_read_rows = {"on": true}, which
--              only the database's owner can write, and the fill of rights in force has ended; until then every reader reads the facts
-- Access       nobody sees or changes anything they could not before: switched on, each reader answers from the rows what it answered from
--              the facts; the application gains no right and no function
-- Way back     the setting set off or deleted, at once; or steps/166.undo.sql, the functions as step 165 left them
-- from_sql: 47509fb5d1fed94b
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_right_ended(p_holder uuid, n uuid, k smallint) RETURNS boolean LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF k IN (1, 2, 3, 6) AND public.core_rights_read_rows() THEN
    RETURN EXISTS (SELECT 1 FROM public.right_end r WHERE r.holder = p_holder AND r.node = n AND r.kind = k AND r.removed_at IS NOT NULL);
  END IF;
  RETURN EXISTS (SELECT 1 FROM public.fact d JOIN public.fact u ON u.tx = d.tx AND u.node = p_holder AND u.source = 'core'
                         AND u.body->>'lid' = d.body->>'lid' AND u.body->>'side' = 'src'
                  WHERE d.node = n AND d.body->>'kind' = k::text AND d.source = 'core' AND d.body->>'op' = 'link.remove' AND d.body->>'side' = 'dst');
END$$;

CREATE OR REPLACE FUNCTION core_sight_end(permission uuid) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION core_is_permission(n uuid) RETURNS boolean LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION core_sight_left() RETURNS TABLE (permission uuid) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION core_sight_gone(x uuid, grp uuid, src text) RETURNS uuid
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE c boolean; cg boolean; res text[]; b jsonb; g uuid; gone boolean;
BEGIN
  IF x IS NULL OR grp IS NULL OR src IS NULL THEN RETURN NULL; END IF;
  SELECT a.chg INTO c FROM public.core_access(ARRAY[x]) a;
  IF NOT FOUND THEN RETURN NULL; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  IF src = 'grant-sight' AND public.core_rights_read_rows() THEN    -- the newest of the writers' newest marks, if the caller may read it
    IF NOT (c OR NOT public.core_fact_change_only(src, '{}'::jsonb, res)) THEN RETURN NULL; END IF;
    SELECT m.grant_id, m.dropped INTO g, gone FROM public.sight_mark m
     WHERE m.node = x AND m.grp = core_sight_gone.grp AND m.src = core_sight_gone.src ORDER BY m.at DESC, m.fact DESC LIMIT 1;
    IF NOT FOUND AND EXISTS (SELECT 1 FROM public.fact f WHERE f.node = x AND f.body->>'kind' = src AND f.source = src
                               AND f.body->>'group' = grp::text) THEN
      RAISE LOG 'rights in force: a hole in sight_mark on %', x;   -- counted in the server's log; this record is read from its facts, below
    ELSIF g IS NULL OR gone THEN RETURN NULL;
    END IF;
  END IF;
  IF g IS NULL THEN
    SELECT f.body INTO b FROM public.fact f
     WHERE f.node = x AND f.body->>'kind' = src AND f.source = src AND f.body->>'group' = grp::text
       AND (c OR NOT public.core_fact_change_only(f.source, f.body, res))
     ORDER BY f.at DESC, f.id DESC LIMIT 1;
    IF b IS NULL OR b ? 'dropped' OR jsonb_typeof(b->'grant') IS DISTINCT FROM 'string'
       OR b->>'grant' !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN RETURN NULL; END IF;
    g := (b->>'grant')::uuid;
  END IF;
  SELECT a.chg INTO cg FROM public.core_access(ARRAY[g]) a;
  IF NOT FOUND THEN RETURN NULL; END IF;
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = g)
     OR EXISTS (SELECT 1 FROM public.fact r WHERE r.node = g AND r.body->>'kind' = 'grant' AND r.body->>'state' IN ('revoked', 'expired')
                AND (cg OR NOT public.core_fact_change_only(r.source, r.body, res))) THEN
    RETURN g;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_grant_ended(x uuid) RETURNS timestamptz LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); xs uuid[];
BEGIN
  IF x IS NULL OR public.core_may_change(x) THEN RETURN NULL; END IF;
  xs := ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5);
  IF NOT public.core_may_see(x) THEN
    RETURN (SELECT max(a.until) FROM public.link a WHERE a.dst = ANY (xs) AND a.kind IN (2, 3) AND a.src = me AND a.until <= now());
  END IF;
  IF public.core_rights_read_rows() THEN       -- the last time the caller left a group that still holds a live change grant here
    RETURN GREATEST(
      (SELECT max(a.until) FROM public.link a
        WHERE a.dst = ANY (xs) AND a.kind = 3 AND a.src = ANY (public.core_groups()) AND a.until <= now()),
      (SELECT max(r.removed_at) FROM public.link g JOIN public.right_end r ON r.holder = me AND r.node = g.src AND r.kind = 1
        WHERE g.dst = ANY (xs) AND g.kind = 3 AND (g.until IS NULL OR g.until > now()) AND NOT g.src = ANY (public.core_groups())));
  END IF;
  RETURN GREATEST(
    (SELECT max(a.until) FROM public.link a
      WHERE a.dst = ANY (xs) AND a.kind = 3 AND a.src = ANY (public.core_groups()) AND a.until <= now()),
    (SELECT max(m.at) FROM public.fact m
      WHERE m.node = me AND m.source = 'core' AND m.body->>'op' = 'link.remove' AND m.body->>'side' = 'src' AND m.body->>'kind' = '1'
        AND EXISTS (SELECT 1 FROM public.link g, public.fact h
                     WHERE g.dst = ANY (xs) AND g.kind = 3 AND (g.until IS NULL OR g.until > now()) AND NOT g.src = ANY (public.core_groups())
                       AND h.node = g.src AND h.source = 'core' AND h.body->>'op' = 'link.remove' AND h.body->>'side' = 'dst'
                       AND h.body->>'kind' = '1' AND h.body->>'lid' = m.body->>'lid')));
END$$;

CREATE OR REPLACE FUNCTION core_lapse_due(lim int) RETURNS TABLE (lapsed int, next_due timestamptz) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; n int := 0; k uuid; w_until timestamptz; w_tx xid8 := pg_snapshot_xmin(pg_current_snapshot());   -- w_tx: the stream position this call reads up to
        more boolean;
        m_until timestamptz; m_tx xid8;                  -- the last mark on k; none yet: every past end is read
        m_age int;                                       -- how many transactions ago m_tx was; null: not to be told from a row's own number
        rows boolean := public.core_rights_read_rows();  -- the clock's place and each grant's last lapse from rights in force (access/rights-now.sql)
BEGIN
  IF public.core_worker() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_worker() THEN
    RAISE EXCEPTION 'the clock is run by the worker only' USING ERRCODE = '42501'; END IF;
  k := public.core_key_id('core:lapse');                 -- the caller is the worker (checked above): the same id on every brain
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = k) THEN
    PERFORM public.core_node_key('core:lapse', '{"kind":"Clock"}');   -- first call on a fresh, migrated or BOOTSTRAP_FIXTURE=1 brain
  END IF;
  PERFORM 1 FROM public.node WHERE id = k FOR UPDATE SKIP LOCKED;     -- one clock writes a window
  IF NOT FOUND THEN lapsed := 0; next_due := NULL; RETURN NEXT; RETURN; END IF;   -- another clock has it: nothing written
  IF rows THEN
    SELECT c.until, c.tx INTO m_until, m_tx FROM public.clock_place c WHERE c.name = 'lapse';
  ELSE
    SELECT (f.body->>'until')::timestamptz, (f.body->>'tx')::xid8 INTO m_until, m_tx
      FROM public.fact f WHERE f.node = k AND f.source = 'clock' AND f.body->>'op' = 'lapse.mark' ORDER BY f.id DESC LIMIT 1;
  END IF;
  w_until := m_until;
  -- a grant's record is written with its row, so a row older than the mark has no record since: its target's facts need not be read. A
  -- row's number is only 32 bits long, and a restored database starts its numbers again: then every row is asked
  m_age := CASE WHEN pg_snapshot_xmax(pg_current_snapshot())::text::bigint - m_tx::text::bigint BETWEEN 0 AND 2000000000 THEN age(m_tx::xid) END;
  -- an end at or past the mark's until, or a grant record written in the stream at or after the mark's tx (committed
  -- late, its end already below the mark); never a grant that already has its lapsed record (this clock's, or link_rec's for an
  -- end already past when it was written), so each lapse is written once
  FOR r IN SELECT l.src, l.kind, l.dst, l.until FROM public.link_grant l
            WHERE l.until IS NOT NULL AND l.until <= now()
              AND (m_until IS NULL OR l.until >= m_until
                   OR (m_age IS NULL OR age(l.xmin) <= m_age)          -- link_rec rewrites the row whenever its end moves
                      AND (rows OR EXISTS (SELECT 1 FROM public.fact g WHERE g.node = l.dst AND g.tx >= m_tx
                                AND g.body->>'side' = 'dst' AND g.body->'kind' = to_jsonb(l.kind)
                                AND CASE WHEN g.source = 'core' THEN (g.body->>'until')::timestamptz = l.until END)))
              AND NOT (rows AND EXISTS (SELECT 1 FROM public.right_end e WHERE e.holder = l.src AND e.node = l.dst AND e.kind = l.kind
                                          AND e.lapsed_until = l.until))
              AND (rows AND l.src <> '00000000-0000-0000-0000-000000000001'::uuid                -- everybody's lapses from before the mark "all" have no row
                   OR NOT EXISTS (SELECT 1 FROM public.fact x WHERE x.node = l.dst
                                AND x.body->>'side' = 'dst' AND x.body->'lapsed' = 'true'::jsonb AND x.body->'kind' = to_jsonb(l.kind)
                                AND CASE WHEN x.source = 'core' THEN (x.body->>'until')::timestamptz = l.until END
                                AND (l.src = '00000000-0000-0000-0000-000000000001'::uuid OR EXISTS (SELECT 1 FROM public.fact y
                                       WHERE y.node = l.src AND y.source = 'core' AND y.body->>'side' = 'src' AND y.body->'lid' = x.body->'lid'))))
            ORDER BY l.until LIMIT least(greatest(coalesce(lim, 500), 1), 5000) LOOP
    PERFORM public.core_lapse_rec(r.src, r.dst, r.kind, r.until); n := n + 1;
    IF r.kind = 3 THEN INSERT INTO public.lapse_sweep (src, dst) VALUES (r.src, r.dst) ON CONFLICT (src, dst) DO UPDATE SET at = now(), node = NULL, writer = NULL; END IF;
    w_until := greatest(w_until, r.until);                -- the latest end time covered so far
  END LOOP;
  IF n > 0 THEN                                          -- the watermark goes with the lapse halves, in this one transaction
    INSERT INTO public.fact (node, body, source)         -- on core:lapse (k); source clock, not core: fact_source_guard keeps core for core_rec
      VALUES (k, jsonb_build_object('op', 'lapse.mark', 'until', w_until, 'tx', w_tx::text), 'clock');
  END IF;
  more := public.core_lapse_sweep(200, n = 0);
  lapsed := n; next_due := CASE WHEN more THEN now() ELSE (SELECT min(l.until) FROM public.link_grant l WHERE l.until > now()) END; RETURN NEXT;
END$$;

CREATE OR REPLACE FUNCTION core_lapse_seen(n uuid, b jsonb) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN   -- plpgsql: the rows of rights in force are made after this file
  RETURN coalesce(b->>'op' = 'link.until' AND (b->>'lapsed')::boolean AND CASE b->>'side'
    WHEN 'src' THEN n = ANY (public.core_groups())
                    AND n <> '00000000-0000-0000-0000-000000000001'::uuid                         -- never a half on "all"'s node
    WHEN 'dst' THEN EXISTS (SELECT 1 FROM public.link l WHERE l.dst = n AND l.kind = (b->>'kind')::smallint
                               AND l.until = (b->>'until')::timestamptz AND l.src = ANY (public.core_groups())
                               AND l.src <> '00000000-0000-0000-0000-000000000001'::uuid   -- "all"'s lapsed grant, its node-side half stays change-only
                               AND CASE WHEN public.core_rights_read_rows() AND EXISTS (SELECT 1 FROM public.right_end e
                                              WHERE e.holder = l.src AND e.node = n AND e.kind = l.kind AND e.lapsed_lid = (b->>'lid')::bigint)
                                        THEN true
                                        ELSE EXISTS (SELECT 1 FROM public.fact y WHERE y.node = l.src AND y.source = 'core'   -- the grant's own lapse:
                                             AND y.body @> jsonb_build_object('side', 'src', 'lid', b->'lid')) END)    -- its src half, same lid
    ELSE false END, false);
END$$;

CREATE OR REPLACE FUNCTION core_search_drain(lim int, ms int) RETURNS TABLE (nodes uuid[], queued bigint, oldest_s numeric) LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); q numeric := abs(coalesce(ms, 0)); tm boolean := current_setting('core.timing', true) = 'on'; t1 timestamptz;
        mt numeric := 0; mi numeric := 0; pk uuid[]; pn uuid[]; r record; k uuid; ts text[]; got uuid[] := '{}';
BEGIN
  IF coalesce(lim, 0) >= 1 AND pg_try_advisory_xact_lock(20261205, 98) THEN
    IF NOT EXISTS (SELECT 1 FROM public.search_drain_at d WHERE d.at > now() - interval '5 seconds') THEN
      INSERT INTO public.search_drain_at (one, at) VALUES (true, now()) ON CONFLICT (one) DO UPDATE SET at = excluded.at;
    END IF;
    SELECT array_agg(q.key), array_agg(q.node) INTO pk, pn
      FROM (SELECT p.key, p.node FROM public.search_pending p ORDER BY p.at LIMIT lim) q
     WHERE pg_try_advisory_xact_lock(20261122, (hashtext(q.key::text || ':' || q.node::text) & 255));
    IF pk IS NOT NULL THEN
      <<nodes>>
      FOR r IN SELECT n.id, n.seq, n.body, n.by FROM public.node n WHERE n.id = ANY (pn) ORDER BY n.id FOR SHARE SKIP LOCKED LOOP
        t1 := clock_timestamp(); ts := public.core_kept_terms(r.body, r."by"); mt := mt + extract(epoch FROM clock_timestamp() - t1) * 1000;
        FOR k IN SELECT u.k FROM unnest(pk, pn) u(k, n) WHERE u.n = r.id LOOP
          t1 := clock_timestamp();
          DELETE FROM public.search_pending p WHERE p.key = k AND p.node = r.id;
          IF FOUND THEN
            got := got || r.id;
            IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = k AND a.dst = r.id AND a.kind BETWEEN 2 AND 3)
               OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.id AND c.kind = 5 AND c.anc = k) THEN
              INSERT INTO public.search_idx (key, term, seq, node) SELECT k, t, r.seq, r.id FROM unnest(ts) t
                ON CONFLICT (key, term, node) DO NOTHING;
            END IF;
          END IF;
          mi := mi + extract(epoch FROM clock_timestamp() - t1) * 1000;
          EXIT nodes WHEN clock_timestamp() - t0 > q * interval '1 millisecond';
        END LOOP;
      END LOOP;
      IF clock_timestamp() - t0 <= q * interval '1 millisecond' THEN
        DELETE FROM public.search_pending p USING unnest(pk, pn) u(k, n)
         WHERE p.key = u.k AND p.node = u.n AND NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = u.n);
      END IF;
    END IF;
    IF pk IS NOT NULL THEN PERFORM public.core_statistics(); END IF;
    -- the fills ask once here, in this one transaction: beside an erase at work the call answers false after 200 ms and they all rest
    IF coalesce(ms, 0) >= 0 AND public.core_fill_may(held => false) THEN   -- a negative ms drains the queue alone: the fills rest
    PERFORM public.core_head_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_order_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_consent_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    IF NOT public.core_rights_filled() THEN PERFORM public.core_rights_fill_more(5000); END IF;
    PERFORM public.core_rights_check_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_names_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_node_rev_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_now_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_life_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    END IF;
    IF tm THEN
      PERFORM public.core_timing_add('core_search_drain.terms', mt);
      PERFORM public.core_timing_add('core_search_drain.insert', mi);
    END IF;
  END IF;
  RETURN QUERY SELECT ARRAY(SELECT DISTINCT u FROM unnest(got) u),
                      (SELECT count(*) FROM (SELECT 1 FROM public.search_pending LIMIT 10000) c),
                      (SELECT round(extract(epoch FROM now() - p.at)::numeric, 1) FROM public.search_pending p ORDER BY p.at LIMIT 1);
END$$;

CREATE OR REPLACE FUNCTION core_report.verify_report() RETURNS TABLE (name text, faults bigint) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE f text; n bigint; m bigint;
BEGIN
  FOR f IN SELECT p.proname FROM pg_proc p JOIN pg_namespace s ON s.oid = p.pronamespace
            WHERE s.nspname = 'public' AND p.proname ~ '^core_[a-z_]*check$' AND p.pronargs = 0 ORDER BY 1 LOOP
    EXECUTE format('SELECT public.%I()', f) INTO n;
    name := f; faults := n; RETURN NEXT;
  END LOOP;
  -- the database's own setting (ALTER DATABASE ... SET synchronous_commit = on): 0 faults when on
  name := 'synchronous_commit'; faults := CASE WHEN EXISTS (SELECT 1 FROM pg_db_role_setting d JOIN pg_database b ON b.oid = d.setdatabase
             WHERE b.datname = current_database() AND d.setrole = 0 AND 'synchronous_commit=on' = ANY (d.setconfig)) THEN 0 ELSE 1 END;
  RETURN NEXT;
  -- listed, not a fault: live grants an ended identity gave
  name := 'core_ended_grants'; faults := (SELECT count(*) FROM public.core_ended_grants()); RETURN NEXT;
  -- listed, not a fault: people deleted before their delete took their sign-in's record too; it still holds the verified email
  name := 'core_deleted_sign_ins'; faults := (SELECT count(*) FROM (SELECT DISTINCT e.node FROM public.fact e WHERE e.source = 'erase' AND e.body->>'op' = 'erase') g
     WHERE EXISTS (SELECT 1 FROM public.fact v WHERE v.node = public.core_key_id_of(public.core_operator(), 'identity:' || g.node)
                      AND v.source = 'signin' AND v.body->>'kind' = 'verified_email')); RETURN NEXT;
  -- a number, not a fault: how many people signed in by the open sign-up, by their budget records; no id
  name := 'core_open_people_count'; faults := (SELECT count(*) FROM public.record_head h JOIN public.node n ON n.id = h.node
     WHERE h.kind = 'Budget' AND n.id = public.core_key_id_of(public.core_operator(), 'node-budget:' || (public.b2_json(n.body)->>'of'))); RETURN NEXT;
  -- numbers, not faults: records an erase left that nobody may change for good, and of them those read only by rights that end
  SELECT x.locked, x.timed INTO n, m FROM public.core_stranded() x;
  name := 'core_stranded_count'; faults := n; RETURN NEXT;
  name := 'core_stranded_timed_count'; faults := m; RETURN NEXT;
  -- and what was given under rights that have run out since, and still stands
  name := 'core_lapse_count'; faults := public.core_lapse_count(); RETURN NEXT;
  -- a number, not a fault: places of makers an erase took that a living holder of change could take, for core_creator_repair
  name := 'core_creator_count'; faults := public.core_creator_count(); RETURN NEXT;
  -- a number, not a fault: rights a declaration gave that still stand and that no declaration names now. It reads the table of those rights
  name := 'core_declared_left_count'; faults := public.core_declared_left_count(); RETURN NEXT;
  -- a number, not a fault: permissions that are over while sight given through them still stands, for core_sight_left_repair. It reads the
  -- marks of such sight by their kind, and for each its newest mark, its link and its permission
  name := 'core_sight_left_count'; faults := (SELECT count(*) FROM public.core_sight_left()); RETURN NEXT;
  name := 'core_rights_holes'; faults := public.core_rights_holes(); RETURN NEXT;
END$$;

-- core_lapse_rec writes the core's own source, so it belongs to core_rec (records/writers.sql): the hand-over of step 119
RESET ROLE;
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
SET LOCAL ROLE core_rec;
CREATE OR REPLACE FUNCTION public.core_lapse_rec(s uuid, d uuid, k smallint, u timestamptz) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b jsonb := jsonb_build_object('op', 'link.until', 'lid', nextval('public.link_rec_seq'), 'kind', k, 'until', u, 'lapsed', true)
                   || CASE WHEN s = '00000000-0000-0000-0000-000000000001'::uuid THEN '{"all": true}'::jsonb ELSE '{}'::jsonb END;   -- a grant to everybody says so
BEGIN   -- the same two half-facts link_rec writes (records/history.sql), same end time: replay is unchanged
  IF s <> '00000000-0000-0000-0000-000000000001'::uuid THEN     -- "all" is no reader to tell: no src half on its node
    INSERT INTO public.fact (node, body, source) VALUES (s, b || '{"side": "src"}', 'core');
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (d, b || '{"side": "dst"}', 'core');
END$$;
SET LOCAL ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
SET ROLE core_owner;
