-- deploy/migrations/43.sql · step 42 -> 43 (core/sql/55-end.sql): the end is a fact (C2) and the lapse record (F17).
-- Adds table node_end (empty at first), index link_grant_until, core_end/_rec, core_ended_at, core_lapse_due/_rec, core_lapse_seen,
-- the end trigger and the node_end upkeep; gives new bodies to core_stream, core_find and core_find_sorted (same signatures and
-- grants), and to link_rec (07-record.sql: a grant written with an end already past carries lapsed), as core_rec inside the
-- hand-over block. No link_lapsed table and no ended overloads (decision 14; M6). Nothing is written by this step (nodata): no node
-- is ended until new code writes an end, and the clock writes its own core:lapse node at its first call. Code of step 40 on runs on
-- it unchanged (every signature kept). Undo: drop what it adds, restore the four step 42 bodies.
-- from_sql: 12802216093d6ff1
-- compat_min: 40
SET ROLE core_owner;

CREATE TABLE node_end (
  node    uuid PRIMARY KEY,                                     -- no key into node: core_erase_self drops an erased node's entry
  fact    bigint NOT NULL,                                      -- the node.end fact
  reason  text NOT NULL,                                        -- one word: person | owner | source | ...
  because bigint,                                               -- the end that caused this one (C3's cascade), else NULL
  at      timestamptz NOT NULL, seq bigint NOT NULL, by uuid NOT NULL);
CREATE INDEX node_end_because ON node_end (because) WHERE because IS NOT NULL;   -- step 5: what an end took down
-- core_app reads it under a wall: an entry shows only when the caller may see its node (the node table's own wall decides)
ALTER TABLE node_end ENABLE ROW LEVEL SECURITY; ALTER TABLE node_end FORCE ROW LEVEL SECURITY;
CREATE POLICY node_end_see ON node_end FOR SELECT USING (EXISTS (SELECT 1 FROM public.node v WHERE v.id = node_end.node));
GRANT SELECT ON node_end TO core_app;

-- the record writer: builds only node.end / node.unend bodies; executable by core_owner only; owned by core_rec (dance below)
CREATE FUNCTION core_end_rec(n uuid, op text, b jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  IF op NOT IN ('node.end', 'node.unend') THEN RAISE EXCEPTION 'not an end record' USING ERRCODE = '22023'; END IF;
  r := nextval('public.fact_id_seq');   -- the id is taken first: core_rec may insert into fact but not read it (07-record.sql:47-48)
  INSERT INTO public.fact (node, id, body, source) VALUES (n, r, jsonb_build_object('op', op) || b, 'core');
  RETURN r;
END$$;

-- core_end(n, reason): a caller who may change n writes its end. Already ended: nothing written, NULL. "all" and a person's own node
-- (core_identity) are never ended here: erase is their door.
CREATE FUNCTION core_end(n uuid, reason text) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF reason IS NULL OR reason !~ '^[a-z][a-z_]{0,31}$' THEN RAISE EXCEPTION 'an end names its reason: one word' USING ERRCODE = '22023'; END IF;
  IF NOT public.core_may_change(n) THEN RAISE EXCEPTION 'caller % may not end node %', public.core_caller(), n USING ERRCODE = '42501'; END IF;
  IF n = '00000000-0000-0000-0000-000000000001'::uuid OR EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = n) THEN
    RAISE EXCEPTION 'a person''s own node and «all» are not ended: erase is their door' USING ERRCODE = '42501';
  END IF;
  PERFORM 1 FROM public.node WHERE id = n FOR NO KEY UPDATE;            -- one end or unend of a node at a time
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = n) THEN RETURN NULL; END IF;
  -- (C4's step adds here: a held node is refused, naming the node that keeps it)
  RETURN public.core_end_rec(n, 'node.end', jsonb_build_object('reason', reason, 'because', NULL));
END$$;
REVOKE ALL ON FUNCTION core_end(uuid, text) FROM PUBLIC; GRANT EXECUTE ON FUNCTION core_end(uuid, text) TO core_app;

-- core_ended_at(n): when n was ended, or NULL when it has no end (C6's "is ended" function, C2a decision 6). SECURITY INVOKER, so
-- node_end's wall applies: a caller who may not see the end reads NULL.
CREATE FUNCTION core_ended_at(n uuid) RETURNS timestamptz LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT e.at FROM public.node_end e WHERE e.node = n
$$;
REVOKE ALL ON FUNCTION core_ended_at(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_ended_at(uuid) TO core_app;

CREATE FUNCTION node_end_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN DELETE FROM public.node_end WHERE node = OLD.node AND fact = OLD.id; RETURN NULL; END IF;   -- erase deletes facts
  INSERT INTO public.node_end VALUES (NEW.node, NEW.id, NEW.body->>'reason', (NEW.body->>'because')::bigint, NEW.at, NEW.seq, NEW."by")
    ON CONFLICT (node) DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER fact_node_end_i AFTER INSERT ON fact FOR EACH ROW WHEN (NEW.source = 'core' AND NEW.body->>'op' = 'node.end') EXECUTE FUNCTION node_end_keep();
CREATE TRIGGER fact_node_end_d AFTER DELETE ON fact FOR EACH ROW WHEN (OLD.source = 'core' AND OLD.body->>'op' = 'node.end') EXECUTE FUNCTION node_end_keep();
-- upkeep like cgrant's (11-cgrant.sql:63-86): core_node_end_rebuilt / _diff / _check / _repair. rebuilt = each node's node.end fact
-- that no node.unend names in `undoes` (step 5), or, once that fact is gone, the hole mark or receipt that replaced it, with the
-- end's own `at` (decision 39). deploy/bin/verify runs every core_*_check, so verify runs this one too.
CREATE FUNCTION core_node_end_rebuilt() RETURNS TABLE (node uuid, fact bigint, reason text, because bigint, at timestamptz, seq bigint, "by" uuid)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT ON (f.node) f.node, f.id, f.body->>'reason', (f.body->>'because')::bigint, f.at, f.seq, f."by"
    FROM public.fact f WHERE f.source = 'core' AND f.body->>'op' = 'node.end' AND EXISTS (SELECT 1 FROM public.node v WHERE v.id = f.node)
   ORDER BY f.node, f.id
$$;
CREATE FUNCTION core_node_end_diff() RETURNS TABLE (node uuid, fact bigint, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH r AS MATERIALIZED (SELECT * FROM public.core_node_end_rebuilt()),
       s AS MATERIALIZED (SELECT e.node, e.fact, e.reason, e.because, e.at, e.seq, e."by" FROM public.node_end e)
  SELECT x.node, x.fact, 'extra' FROM (SELECT * FROM s EXCEPT SELECT * FROM r) x
  UNION ALL SELECT y.node, y.fact, 'missing' FROM (SELECT * FROM r EXCEPT SELECT * FROM s) y
$$;
CREATE FUNCTION core_node_end_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$ SELECT count(*) FROM public.core_node_end_diff() $$;
CREATE FUNCTION core_node_end_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  LOCK TABLE public.node_end IN SHARE MODE;
  DROP TABLE IF EXISTS pg_temp.core_node_end_rb;
  CREATE TEMP TABLE core_node_end_rb ON COMMIT DROP AS SELECT * FROM public.core_node_end_rebuilt();
  DELETE FROM public.node_end e WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_node_end_rb r WHERE r.node = e.node AND r.fact = e.fact
     AND r.reason = e.reason AND r.because IS NOT DISTINCT FROM e.because AND r.at = e.at AND r.seq = e.seq AND r."by" = e."by");
  GET DIAGNOSTICS a = ROW_COUNT;
  INSERT INTO public.node_end SELECT * FROM pg_temp.core_node_end_rb ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS b = ROW_COUNT;
  ANALYZE public.node_end;
  RETURN a + b;
END$$;

-- ---- grants past their end time: the clock's lapse record (F17). No link_lapsed table (decision 14): the clock's watermark on
-- core:lapse says how far it has written.
CREATE INDEX link_grant_until ON link_grant (until) WHERE until IS NOT NULL;
CREATE FUNCTION core_lapse_rec(s uuid, d uuid, k smallint, u timestamptz) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b jsonb := jsonb_build_object('op', 'link.until', 'lid', nextval('public.link_rec_seq'), 'kind', k, 'until', u, 'lapsed', true);
BEGIN   -- the same two half-facts link_rec writes (07-record.sql:40-42), same end time: replay is unchanged
  IF s <> '00000000-0000-0000-0000-000000000001'::uuid THEN     -- "all" is no reader to tell: no src half on its node
    INSERT INTO public.fact (node, body, source) VALUES (s, b || '{"side": "src"}', 'core');
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (d, b || '{"side": "dst"}', 'core');
END$$;
-- core_lapse_due(lim): at most lim lapses written, oldest end first; next_due = the soonest end still ahead. The worker only (W3).
CREATE FUNCTION core_lapse_due(lim int) RETURNS TABLE (lapsed int, next_due timestamptz) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; n int := 0; k uuid; w_until timestamptz; w_tx xid8 := pg_snapshot_xmin(pg_current_snapshot());   -- w_tx: the stream position this call reads up to (19-fact-tx.sql)
        m_until timestamptz; m_tx xid8;                  -- the last mark on k (decision 14); none yet: every past end is read
BEGIN
  IF public.core_worker() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_worker() THEN
    RAISE EXCEPTION 'the clock is run by the worker only' USING ERRCODE = '42501'; END IF;
  k := public.core_key_id('core:lapse');                 -- the caller is the worker (checked above): the same id on every brain
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = k) THEN
    PERFORM public.core_node_key('core:lapse', '{"kind":"Clock"}');   -- first call on a fresh, migrated or BOOTSTRAP_FIXTURE=1 brain
  END IF;
  PERFORM 1 FROM public.node WHERE id = k FOR UPDATE SKIP LOCKED;     -- Review 36: one clock writes a window
  IF NOT FOUND THEN lapsed := 0; next_due := NULL; RETURN NEXT; RETURN; END IF;   -- another clock has it: nothing written
  SELECT (f.body->>'until')::timestamptz, (f.body->>'tx')::xid8 INTO m_until, m_tx
    FROM public.fact f WHERE f.node = k AND f.source = 'clock' AND f.body->>'op' = 'lapse.mark' ORDER BY f.id DESC LIMIT 1;
  w_until := m_until;
  -- decision 14: an end at or past the mark's until, or a grant record written in the stream at or after the mark's tx (committed
  -- late, its end already below the mark); never a grant that already has its lapsed record (this clock's, or link_rec's for an
  -- end already past when it was written), so each lapse is written once
  FOR r IN SELECT l.src, l.kind, l.dst, l.until FROM public.link_grant l
            WHERE l.until IS NOT NULL AND l.until <= now()
              AND (m_until IS NULL OR l.until >= m_until
                   OR EXISTS (SELECT 1 FROM public.fact g WHERE g.node = l.dst AND g.tx >= m_tx
                                AND g.body->>'side' = 'dst' AND g.body->'kind' = to_jsonb(l.kind)
                                AND CASE WHEN g.source = 'core' THEN (g.body->>'until')::timestamptz = l.until END))
              AND NOT EXISTS (SELECT 1 FROM public.fact x WHERE x.node = l.dst
                                AND x.body->>'side' = 'dst' AND x.body->'lapsed' = 'true'::jsonb AND x.body->'kind' = to_jsonb(l.kind)
                                AND CASE WHEN x.source = 'core' THEN (x.body->>'until')::timestamptz = l.until END
                                AND (l.src = '00000000-0000-0000-0000-000000000001'::uuid OR EXISTS (SELECT 1 FROM public.fact y
                                       WHERE y.node = l.src AND y.source = 'core' AND y.body->>'side' = 'src' AND y.body->'lid' = x.body->'lid')))
            ORDER BY l.until LIMIT least(greatest(coalesce(lim, 500), 1), 5000) LOOP
    PERFORM public.core_lapse_rec(r.src, r.dst, r.kind, r.until); n := n + 1;
    w_until := greatest(w_until, r.until);                -- the latest end time covered so far
  END LOOP;
  IF n > 0 THEN                                          -- decision 14: the watermark goes with the lapse halves, in this one transaction
    INSERT INTO public.fact (node, body, source)         -- on core:lapse (k); source clock, not core: fact_source_guard keeps core for core_rec
      VALUES (k, jsonb_build_object('op', 'lapse.mark', 'until', w_until, 'tx', w_tx::text), 'clock');
  END IF;
  lapsed := n; next_due := (SELECT min(l.until) FROM public.link_grant l WHERE l.until > now()); RETURN NEXT;
END$$;
REVOKE ALL ON FUNCTION core_lapse_due(int) FROM PUBLIC; GRANT EXECUTE ON FUNCTION core_lapse_due(int) TO core_app;

-- core_lapse_seen(n, b): a clock lapse half (link_rec's link.until with lapsed true, written by core_lapse_rec) that its holder may
-- read, though a core record is change-only (access coverage G6; R8: an outcome at each end). The src half is on the holder's node:
-- the holder reads it, and each member of a holder group (core_groups()), even where it may not see that node (an automation's
-- identity does not see its own). The dst half is on the granted node: whoever had the grant reads it while the grant's link is
-- kept (C8 removes it after remove_after_hours). A half names no other end (07-record.sql), so the dst half is tied to its holder by
-- its lid: the holder's src half carries the same lid. "all"'s has none (N1), so it matches nobody. The owner's: called inside
-- core_stream, never by core_app.
CREATE FUNCTION core_lapse_seen(n uuid, b jsonb) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(b->>'op' = 'link.until' AND (b->>'lapsed')::boolean AND CASE b->>'side'
    WHEN 'src' THEN n = ANY (public.core_groups())
                    AND n <> '00000000-0000-0000-0000-000000000001'::uuid                         -- N1: never a half on "all"'s node
    WHEN 'dst' THEN EXISTS (SELECT 1 FROM public.link l WHERE l.dst = n AND l.kind = (b->>'kind')::smallint
                               AND l.until = (b->>'until')::timestamptz AND l.src = ANY (public.core_groups())
                               AND l.src <> '00000000-0000-0000-0000-000000000001'::uuid   -- N1: "all"'s lapsed grant, its node-side half stays change-only
                               AND EXISTS (SELECT 1 FROM public.fact y WHERE y.node = l.src AND y.source = 'core'   -- the grant's own lapse:
                                             AND y.body @> jsonb_build_object('side', 'src', 'lid', b->'lid')))      -- its src half, same lid
    ELSE false END, false)
$$;
REVOKE ALL ON FUNCTION core_lapse_seen(uuid, jsonb) FROM PUBLIC;

-- core_stream, re-made (step 31's body, two lines changed for G6): a holder's lapse half passes though it is a core record
CREATE OR REPLACE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE res text[];
BEGIN
  IF nullif(current_setting('core.caller', true), '') IS NULL OR lo IS NULL OR hi IS NULL THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH w AS MATERIALIZED (
      SELECT f.id, f.node, public.core_fact_change_only(f.source, f.body, res) AS co,
             CASE WHEN f.source = 'core' AND f.body ? 'lapsed' THEN public.core_lapse_seen(f.node, f.body) ELSE false END AS ls   -- G6
        FROM public.fact f
       WHERE f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.id > coalesce(after, 0)
         AND (nodes IS NULL OR f.node = ANY (nodes))),
    v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ARRAY(SELECT DISTINCT w.node FROM w)) a),
    k AS MATERIALIZED (
      SELECT w.id, w.node FROM w LEFT JOIN v ON v.id = w.node WHERE (v.id IS NOT NULL AND (v.chg OR NOT w.co)) OR w.ls   -- G6: a holder's lapse half
       ORDER BY w.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1))
    SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM k JOIN public.fact f ON f.node = k.node AND f.id = k.id
     ORDER BY f.id;
END$$;

-- core_find and core_find_sorted, re-made here (CREATE OR REPLACE, the same signatures and grants): 47-find.sql's bodies byte for byte,
-- each with one more match line, which C2a reserved (C2a decision 6): an ended node (core_ended_at) only when `ended` is true.
CREATE OR REPLACE FUNCTION core_find(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                          below bigint, up boolean, lim int, scan int)
RETURNS TABLE (id uuid, seq bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[]; rid uuid[]; rs bigint[];
BEGIN
  IF me IS NULL OR coalesce(lim, 0) < 1 OR coalesce(scan, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))
     OR (words IS NOT NULL AND coalesce(cardinality(ws), 0) = 0) THEN RETURN; END IF;
  t1 := coalesce(ws[1], '#kind:' || kind, '#all');
  more := ws[2:] || CASE WHEN kind IS NOT NULL AND ws[1] IS NOT NULL THEN ARRAY['#kind:' || kind] ELSE '{}'::text[] END;
  IF inside IS NOT NULL THEN
    IF NOT public.core_may_see(inside) THEN RETURN; END IF;
    ks := ARRAY[inside];
  ELSIF held IS NOT NULL THEN
    IF NOT held = ANY (public.core_groups()) THEN RETURN; END IF;
    ks := ARRAY[held];
  ELSE
    ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
    ks := ks || ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                        AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                                      AND (a.until IS NULL OR a.until > now())));
  END IF;
  -- the candidates: per key the next `scan` entries past the cursor, read from the index in its own direction (two statements: an
  -- ORDER BY over a CASE would sort), one per node (DISTINCT ON seq), merged, the first `scan` in order
  IF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq > below ORDER BY g.seq LIMIT scan) y
        ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq < below ORDER BY g.seq DESC LIMIT scan) y
        ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF up THEN
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan) y
      ORDER BY y.seq LIMIT scan) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan) y
      ORDER BY y.seq DESC LIMIT scan) x;
  END IF;
  IF cn IS NULL THEN RETURN; END IF;
  SELECT array_agg(z.x ORDER BY z.i), array_agg(z.s ORDER BY z.i) INTO rid, rs FROM (
    SELECT c.x, c.s, c.i FROM unnest(cn, cs) WITH ORDINALITY c(x, s, i), public.core_access(cn) a, public.node v
     WHERE a.id = c.x AND v.id = c.x
       AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
       AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                      AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
       AND (cond IS NULL OR public.core_when(json_build_object('record', CASE WHEN public.b2_json(v.body) IS NOT NULL THEN v.body::json END), cond, now()))
       AND (ended OR public.core_ended_at(c.x) IS NULL)          -- an ended node only with ended=1
     ORDER BY c.i LIMIT lim) z;
  RETURN QUERY SELECT u.x, u.s FROM unnest(rid, rs) u(x, s);
  IF coalesce(cardinality(rid), 0) < lim AND cardinality(cn) = scan THEN RETURN QUERY SELECT NULL::uuid, cs[scan]; END IF;
END$$;

CREATE OR REPLACE FUNCTION core_find_sorted(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                                 f text, ah boolean, ae numeric, av text, aseq bigint, up boolean, lim int, most int)
RETURNS TABLE (id uuid, seq bigint, h boolean, e numeric, v text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
-- body: core_find's keys and candidates with no scan bound and no cursor (the set is read whole, at most most + 1 entries, else
-- RAISE ... USING ERRCODE = '54000'); core_find's filters, the ended line among them; for each match h = value present, e = core_epoch(value), v = value text
-- (f NULL: h true, e = extract(epoch FROM node.at), v NULL); the matches past (ah, ae, av, aseq) in the order
-- h DESC, e DESC NULLS LAST, v COLLATE "C" DESC, seq DESC (each flipped when up), the first lim
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[];
BEGIN
  IF me IS NULL OR coalesce(lim, 0) < 1 OR coalesce(most, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))
     OR (words IS NOT NULL AND coalesce(cardinality(ws), 0) = 0) THEN RETURN; END IF;
  t1 := coalesce(ws[1], '#kind:' || kind, '#all');
  more := ws[2:] || CASE WHEN kind IS NOT NULL AND ws[1] IS NOT NULL THEN ARRAY['#kind:' || kind] ELSE '{}'::text[] END;
  IF inside IS NOT NULL THEN
    IF NOT public.core_may_see(inside) THEN RETURN; END IF;
    ks := ARRAY[inside];
  ELSIF held IS NOT NULL THEN
    IF NOT held = ANY (public.core_groups()) THEN RETURN; END IF;
    ks := ARRAY[held];
  ELSE
    ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
    ks := ks || ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                        AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                                      AND (a.until IS NULL OR a.until > now())));
  END IF;
  -- the candidates: per key every entry of the set, one per node (DISTINCT ON seq), at most most + 1 read; past most, refused
  IF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g LIMIT most + 1) y
      ORDER BY y.seq LIMIT most + 1) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         LIMIT most + 1) y
      ORDER BY y.seq LIMIT most + 1) x;
  END IF;
  IF coalesce(cardinality(cn), 0) > most THEN
    RAISE EXCEPTION 'find: more than % candidates to sort', most USING ERRCODE = '54000';
  END IF;
  IF cn IS NULL THEN RETURN; END IF;
  -- the matches with their order key: h, then e present (en) and e, then v, then seq, each coalesced so that one comparison of the
  -- five gives both the order and the place past the cursor; f NULL orders by the last write (node.at). One statement for both
  -- directions: up flips each key
  RETURN QUERY SELECT m.x, m.s, m.h, m.e, m.v FROM (
    SELECT c.x, c.s, o.h, o.e, o.v, o.e IS NOT NULL AS en, coalesce(o.e, 0) AS ec, coalesce(o.v, '') COLLATE "C" AS vc
      FROM unnest(cn, cs) c(x, s), public.core_access(cn) a, public.node n,
           LATERAL (SELECT CASE WHEN f IS NULL THEN true ELSE (public.b2_json(n.body) ->> f) IS NOT NULL END AS h,
                           CASE WHEN f IS NULL THEN extract(epoch FROM n.at) ELSE public.core_epoch(CASE WHEN public.b2_json(n.body) IS NOT NULL THEN n.body::json -> f END) END AS e,
                           CASE WHEN f IS NOT NULL THEN public.b2_json(n.body) ->> f END AS v) o
     WHERE a.id = c.x AND n.id = c.x
       AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
       AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                      AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
       AND (ended OR public.core_ended_at(c.x) IS NULL)          -- an ended node only with ended=1
       AND (cond IS NULL OR public.core_when(json_build_object('record', CASE WHEN public.b2_json(n.body) IS NOT NULL THEN n.body::json END), cond, now()))) m
   WHERE ah IS NULL
      OR (up AND (m.h, m.en, m.ec, m.vc, m.s) > (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq))
      OR (NOT up AND (m.h, m.en, m.ec, m.vc, m.s) < (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq))
   ORDER BY CASE WHEN up THEN NOT m.h ELSE m.h END DESC, CASE WHEN up THEN NOT m.en ELSE m.en END DESC,
            CASE WHEN up THEN -m.ec ELSE m.ec END DESC, CASE WHEN up THEN NULL ELSE m.vc END DESC, CASE WHEN up THEN m.vc END,
            CASE WHEN up THEN -m.s ELSE m.s END DESC
   LIMIT lim;
END$$;

-- the two record writers go to core_rec, as 07-record.sql:73-85 does for node_rec and link_rec (grants for this step's transaction
-- only, then taken back); core_rec grants EXECUTE on them to core_owner only
RESET ROLE;
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
ALTER FUNCTION core_end_rec(uuid, text, jsonb) OWNER TO core_rec; ALTER FUNCTION core_lapse_rec(uuid, uuid, smallint, timestamptz) OWNER TO core_rec;
SET LOCAL ROLE core_rec;   -- the new owner grants, after the ALTERs: a grant made before them would turn into core_rec's own entry
GRANT EXECUTE ON FUNCTION core_end_rec(uuid, text, jsonb), core_lapse_rec(uuid, uuid, smallint, timestamptz) TO core_owner;
-- link_rec is core_rec's (07-record.sql): its new body is made by its owner, in the block that lets it create
CREATE OR REPLACE FUNCTION link_rec() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.link; op text; b jsonb;
BEGIN
  IF TG_OP = 'DELETE' THEN r := OLD; op := 'link.remove';
  ELSIF TG_OP = 'INSERT' THEN r := NEW; op := 'link.add';
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NULL; END IF;
    r := NEW; op := 'link.until';
  END IF;
  b := jsonb_build_object('op', op, 'lid', nextval('public.link_rec_seq'), 'kind', r.kind);
  IF op <> 'link.remove' AND r.until IS NOT NULL THEN b := b || jsonb_build_object('until', r.until); END IF;
  IF op <> 'link.remove' AND r.kind IN (2, 3) AND r.until <= now() THEN b := b || '{"lapsed": true}'::jsonb; END IF;   -- C6, decision 14: a grant written with an end already past is on the record as lapsed at once; the clock writes no second one
  INSERT INTO public.fact (node, body, source) VALUES (r.src, b || '{"side": "src"}'::jsonb, 'core'), (r.dst, b || '{"side": "dst"}'::jsonb, 'core');
  RETURN NULL;
END$$;
SET LOCAL ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
