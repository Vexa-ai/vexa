-- Ends. A node is ended, never deleted: the end is a fact (node.end), and node_end is derived from those facts.
-- An ended node is read and changed as before; lists leave it out. An ended caller has no rights until its end is undone. No link is
-- deleted. An ended group keeps granting to its members.
-- The operator, the worker and the last member of the operator's group are never ended: nobody could undo it.
SET ROLE core_owner;

CREATE TABLE node_end (
  node    uuid PRIMARY KEY,                                     -- no key into node: core_erase_self drops an erased node's entry
  fact    bigint NOT NULL,                                      -- the node.end fact
  reason  text NOT NULL,                                        -- one word: person | owner | source | ...
  because bigint,                                               -- the end that caused this one, else NULL
  at      timestamptz NOT NULL, seq bigint NOT NULL, by uuid NOT NULL);
CREATE INDEX node_end_because ON node_end (because) WHERE because IS NOT NULL;   -- what an end took down
-- The application reads it under a wall: an entry shows only when the caller may see its node.
ALTER TABLE node_end ENABLE ROW LEVEL SECURITY;
 ALTER TABLE node_end FORCE ROW LEVEL SECURITY;
CREATE POLICY node_end_see ON node_end FOR SELECT USING (EXISTS (SELECT 1 FROM public.node v WHERE v.id = node_end.node));
GRANT SELECT ON node_end TO core_app;

-- When n was ended, or NULL when it has no end. It runs as its caller, so node_end's wall applies: a caller who may not see the end reads NULL.
CREATE FUNCTION core_ended_at(n uuid) RETURNS timestamptz LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT e.at FROM public.node_end e WHERE e.node = n
$$;

-- The record's writer: it makes only node.end and node.unend bodies, and runs as core_rec (records/writers.sql).
CREATE FUNCTION core_end_rec(n uuid, op text, b jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  IF op NOT IN ('node.end', 'node.unend') THEN RAISE EXCEPTION 'not an end record' USING ERRCODE = '22023'; END IF;
  r := nextval('public.fact_id_seq');   -- the id is taken first: core_rec may insert into fact but not read it (records/history.sql)
  INSERT INTO public.fact (node, id, body, source) VALUES (n, r, jsonb_build_object('op', op) || b, 'core');
  RETURN r;
END$$;

-- A caller who may change n ends it. Already ended: nothing is written, NULL. "all" and a person's own node are never ended here: erase is
-- the way for those.
CREATE FUNCTION core_end(n uuid, reason text) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF reason IS NULL OR reason !~ '^[a-z][a-z_]{0,31}$' THEN RAISE EXCEPTION 'an end names its reason: one word' USING ERRCODE = '22023'; END IF;
  IF NOT public.core_may_change(n) THEN RAISE EXCEPTION 'caller % may not end node %', public.core_caller(), n USING ERRCODE = '42501'; END IF;
  IF n = '00000000-0000-0000-0000-000000000001'::uuid OR EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = n) THEN
    RAISE EXCEPTION 'a person''s own node and "all" are not ended: erase is their door' USING ERRCODE = '42501';
  END IF;
  PERFORM 1 FROM public.node WHERE id = n FOR NO KEY UPDATE;            -- one end or unend of a node at a time
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = n) THEN RETURN NULL; END IF;
  -- a held node is refused, naming the node that keeps it (records/owners.sql)
  RETURN public.core_end_rec(n, 'node.end', jsonb_build_object('reason', reason, 'because', NULL));
END$$;

-- A caller who may change n brings it back. Not ended: nothing is written, NULL. The fact goes through core_end_rec; node_end_keep then
-- deletes the node_end entry, and node_end_back queues what n owns, to be brought back too.
CREATE FUNCTION core_unend(n uuid, reason text) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE e public.node_end;
BEGIN
  IF reason IS NULL OR reason !~ '^[a-z][a-z_]{0,31}$' THEN RAISE EXCEPTION 'an undo names its reason: one word' USING ERRCODE = '22023'; END IF;
  IF NOT public.core_may_change(n) THEN RAISE EXCEPTION 'caller % may not bring back node %', public.core_caller(), n USING ERRCODE = '42501'; END IF;
  PERFORM 1 FROM public.node WHERE id = n FOR NO KEY UPDATE;            -- one end or unend of a node at a time
  SELECT * INTO e FROM public.node_end WHERE node = n;
  IF NOT FOUND THEN RETURN NULL; END IF;
  RETURN public.core_end_rec(n, 'node.unend', jsonb_build_object('reason', reason, 'undoes', e.fact, 'because', NULL));
END$$;

-- node_end follows the facts.
CREATE FUNCTION node_end_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN DELETE FROM public.node_end WHERE node = OLD.node AND fact = OLD.id; RETURN NULL; END IF;   -- erase deletes facts
  IF NEW.body->>'op' = 'node.unend' THEN                                 -- the end it undoes leaves node_end
    DELETE FROM public.node_end WHERE node = NEW.node AND fact = (NEW.body->>'undoes')::bigint;
    RETURN NULL;
  END IF;
  INSERT INTO public.node_end VALUES (NEW.node, NEW.id, NEW.body->>'reason', (NEW.body->>'because')::bigint, NEW.at, NEW.seq, NEW."by")
    ON CONFLICT (node) DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER fact_node_end_i AFTER INSERT ON fact FOR EACH ROW WHEN (NEW.source = 'core' AND NEW.body->>'op' IN ('node.end', 'node.unend')) EXECUTE FUNCTION node_end_keep();
CREATE TRIGGER fact_node_end_d AFTER DELETE ON fact FOR EACH ROW WHEN (OLD.source = 'core' AND OLD.body->>'op' = 'node.end') EXECUTE FUNCTION node_end_keep();

-- Refuses the end of a node that must stay live. Every end is one fact shape, whoever writes it, so one check covers them all.
CREATE FUNCTION fact_end_kept() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.node = public.core_operator() OR NEW.node = public.core_worker() THEN
    RAISE EXCEPTION 'node % is the operator or the worker and is never ended', NEW.node USING ERRCODE = '42501';
  END IF;
  IF public.core_operator() IS NOT NULL AND NEW.node <> public.core_operator() AND public.core_operator() IN (SELECT public.core_operator_walk(NULL))
     AND public.core_operator() NOT IN (SELECT public.core_operator_walk(NEW.node)) THEN   -- a group on the first operator's only path
    RAISE EXCEPTION 'node % holds the first operator''s id in the operator''s group and is not ended', NEW.node USING ERRCODE = '42501';
  END IF;
  IF NEW.node IN (SELECT public.core_operator_walk(NULL))         -- never the last member, nor a group on the last person's path
     AND public.core_operator_remains(NULL) AND NOT public.core_operator_remains(NEW.node) THEN
    RAISE EXCEPTION 'node % is the last member of the operator''s group and is never ended', NEW.node USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER fact_end_kept BEFORE INSERT ON fact FOR EACH ROW
  WHEN (NEW.source = 'core' AND NEW.body->>'op' = 'node.end') EXECUTE FUNCTION fact_end_kept();

-- ---- Grants past their end time
-- The worker writes a lapse record for each grant whose end time has passed. When it was a right to change, what its holder filed or gave under it
-- ends next, a little with each call, as when the right is ended by hand (access/lost-rights.sql).
CREATE FUNCTION core_lapse_rec(s uuid, d uuid, k smallint, u timestamptz) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b jsonb := jsonb_build_object('op', 'link.until', 'lid', nextval('public.link_rec_seq'), 'kind', k, 'until', u, 'lapsed', true)
                   || CASE WHEN s = '00000000-0000-0000-0000-000000000001'::uuid THEN '{"all": true}'::jsonb ELSE '{}'::jsonb END;   -- a grant to everybody says so
BEGIN   -- the same two half-facts link_rec writes (records/history.sql), same end time: replay is unchanged
  IF s <> '00000000-0000-0000-0000-000000000001'::uuid THEN     -- "all" is no reader to tell: no src half on its node
    INSERT INTO public.fact (node, body, source) VALUES (s, b || '{"side": "src"}', 'core');
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (d, b || '{"side": "dst"}', 'core');
END$$;

-- At most lim lapses written, oldest end first; next_due is the soonest end still ahead, or now while what lapsed rights left is still
-- being ended: then the worker calls again at its next tick. The worker only.
CREATE FUNCTION core_lapse_due(lim int) RETURNS TABLE (lapsed int, next_due timestamptz) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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

-- Whether the caller may read this record of a grant that ran out. Records of the core need change on their node; these do not, so that
-- each side learns the outcome. The holder's half is read by the holder and by each member of a holding group. The node's half is read by
-- whoever had the grant, while the grant's link is kept: a half names no other end, so it is tied to the holder by the pair number both
-- halves carry. For a grant of "all" there is no holder's half, so nobody matches.
-- With rights in force read, the grant's last lapse answers when it is this one; an earlier lapse of the same grant asks the facts.
CREATE FUNCTION core_lapse_seen(n uuid, b jsonb) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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

-- ---- Upkeep
-- Upkeep. What node_end must be: each node's node.end fact that no node.unend names in `undoes`, or, once that fact is gone, the receipt
-- that replaced it, with the end's own `at`.
CREATE FUNCTION core_node_end_rebuilt() RETURNS TABLE (node uuid, fact bigint, reason text, because bigint, at timestamptz, seq bigint, "by" uuid)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT ON (f.node) f.node, f.id, f.body->>'reason', (f.body->>'because')::bigint, f.at, f.seq, f."by"
    FROM public.fact f WHERE f.source = 'core' AND f.body->>'op' = 'node.end' AND EXISTS (SELECT 1 FROM public.node v WHERE v.id = f.node)
     AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = f.node AND u.source = 'core' AND u.body->>'op' = 'node.unend'
                       AND u.body->>'undoes' = f.id::text)                    -- an undone end is no end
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

-- How many ended nodes some read of the core still answers for. Zero on a sound store.
CREATE FUNCTION core_ended_holder_check() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; n bigint := 0; me text := current_setting('core.caller', true);
BEGIN
  FOR r IN SELECT DISTINCT ON (e.node) e.node AS h, a.dst AS t FROM public.node_end e, public.link a
            WHERE a.kind BETWEEN 2 AND 3 AND (a.until IS NULL OR a.until > now())
              AND (a.src = e.node OR a.src IN (SELECT c.anc FROM public.closure c WHERE c.node = e.node AND c.kind = 1))
            ORDER BY e.node, a.dst LOOP
    PERFORM set_config('core.caller', r.h::text, true);
    IF public.core_may_see(r.t) OR cardinality(public.core_groups()) > 0 THEN n := n + 1; END IF;
  END LOOP;
  PERFORM set_config('core.caller', coalesce(me, ''), true);
  RETURN n;
END$$;

-- Live grants that an ended identity gave. They stay in force on nodes other people control, as an ended group's do; the owner can revoke
-- them. This is a count beside the report, not a fault, so it is not named _check.
CREATE FUNCTION core_ended_grants() RETURNS TABLE (gave uuid, holder uuid, target uuid, kind int) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT a.by, a.src, a.dst, a.kind FROM public.link a
   WHERE a.kind BETWEEN 2 AND 3 AND a.src <> a.dst AND (a.until IS NULL OR a.until > now())
     AND EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = a.by)
$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_ended_at(uuid), core_end(uuid, text), core_unend(uuid, text), core_lapse_due(int) TO core_app;
