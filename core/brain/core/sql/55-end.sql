-- core/sql/55-end.sql · schema step 43 (C6): the end is a fact (C2) and the lapse record (F17). core_end writes node.end (source core)
-- through core_end_rec, which runs as core_rec: only core_rec writes source core (07-record.sql:10-17). node_end is derived from those
-- facts, kept by trigger, rebuildable; lists filter on it inside SQL (core_ended_at). Access is unchanged: an ended node is read and
-- changed exactly as before. The clock (core_lapse_due, run by the worker) writes a lapse record for each grant past its end time.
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

-- core_unend(n, reason): a caller who may change n brings it back (C10). Not ended: nothing written, NULL. The fact goes through
-- core_end_rec; node_end_keep deletes its node_end entry, and node_end_back queues what n owns for the cascade's revive.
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
REVOKE ALL ON FUNCTION core_unend(uuid, text) FROM PUBLIC; GRANT EXECUTE ON FUNCTION core_unend(uuid, text) TO core_app;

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
  IF NEW.body->>'op' = 'node.unend' THEN                                 -- C10: the end it undoes leaves node_end
    DELETE FROM public.node_end WHERE node = NEW.node AND fact = (NEW.body->>'undoes')::bigint;
    RETURN NULL;
  END IF;
  INSERT INTO public.node_end VALUES (NEW.node, NEW.id, NEW.body->>'reason', (NEW.body->>'because')::bigint, NEW.at, NEW.seq, NEW."by")
    ON CONFLICT (node) DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER fact_node_end_i AFTER INSERT ON fact FOR EACH ROW WHEN (NEW.source = 'core' AND NEW.body->>'op' IN ('node.end', 'node.unend')) EXECUTE FUNCTION node_end_keep();
CREATE TRIGGER fact_node_end_d AFTER DELETE ON fact FOR EACH ROW WHEN (OLD.source = 'core' AND OLD.body->>'op' = 'node.end') EXECUTE FUNCTION node_end_keep();

-- C10 (decision 35): entries that leave node_end (an undo, an erase) queue the nodes each one owned (kind 6) in core_carry; the
-- cascade (57-link-life.sql) brings back each one ended for reason owner, and so on down the owner links
CREATE FUNCTION node_end_back() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.core_carry (node) SELECT DISTINCT l.src FROM gone g, public.link l WHERE l.dst = g.node AND l.kind = 6
    ON CONFLICT (node) DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER node_end_back AFTER DELETE ON node_end REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION node_end_back();
-- upkeep like cgrant's (11-cgrant.sql:63-86): core_node_end_rebuilt / _diff / _check / _repair. rebuilt = each node's node.end fact
-- that no node.unend names in `undoes` (step 5), or, once that fact is gone, the hole mark or receipt that replaced it, with the
-- end's own `at` (decision 39). deploy/bin/verify runs every core_*_check, so verify runs this one too.
CREATE FUNCTION core_node_end_rebuilt() RETURNS TABLE (node uuid, fact bigint, reason text, because bigint, at timestamptz, seq bigint, "by" uuid)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT ON (f.node) f.node, f.id, f.body->>'reason', (f.body->>'because')::bigint, f.at, f.seq, f."by"
    FROM public.fact f WHERE f.source = 'core' AND f.body->>'op' = 'node.end' AND EXISTS (SELECT 1 FROM public.node v WHERE v.id = f.node)
     AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = f.node AND u.source = 'core' AND u.body->>'op' = 'node.unend'
                       AND u.body->>'undoes' = f.id::text)                    -- C10: an undone end is no end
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

-- Step 64 (70-order-index.sql): when a kind is named, no words are, its index is filled (order_fill done) and the where's top-level all bounds a field the kind's Type lists in
-- list_orders, both bodies below take their candidates from order_idx's range on it (core_order_field, core_order_cands); the filters are unchanged.
-- Step 63 (69-find-facts.sql): a where may read record.facts.<kind>.<field>, the newest fact of that kind the caller may read (its body,
-- with `at` its write time); both bodies below hand core_when_rec the record with those facts (core_rec_facts), only when the where names one.
-- core_find and core_find_sorted, re-made here (CREATE OR REPLACE, the same signatures and grants): 47-find.sql's bodies byte for byte,
-- each with one more match line, which C2a reserved (C2a decision 6): an ended node (core_ended_at) only when `ended` is true.
-- core_find_sorted is re-bodied again (schema step: sorted find speed): the same answers, the order keys from one read of each
-- record and the filters only on the sorted candidates from the front (its own comment says how).
-- core_when_rec(r, b, w, t): core_when(json_build_object('record', <b as json, or null>), w, t) with the record given already parsed: r is
-- b2_json(b). The same answers. core_when reads the record's whole
-- text again for every condition (json #>); here each condition is one lookup in r. A number under a time test is read from the text, as
-- core_epoch needs it as written (jsonb writes 1e3 as 1000). `in` for a string, number, true, false or null is jsonb's own @>, the
-- same equality core_cmp reads item by item. A record with one key twice is read as jsonb and the worker read it (the last).
CREATE FUNCTION core_when_rec(r jsonb, b text, w jsonb, t timestamptz) RETURNS boolean LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE j text; a jsonb; i jsonb; y boolean; x jsonb; k text[]; o text; v text; e numeric; now_s numeric := extract(epoch FROM t);
BEGIN
  IF w IS NULL OR w = '{}'::jsonb THEN RETURN true; END IF;
  j := CASE WHEN w ? 'all' THEN 'all' ELSE 'any' END;
  a := w -> j;
  FOR n IN 0 .. coalesce(jsonb_array_length(a), 0) - 1 LOOP
    i := a -> n;
    IF i ? 'all' OR i ? 'any' THEN y := public.core_when_rec(r, b, i, t);
    ELSE
      k := string_to_array(i ->> 'path', '.'); o := i ->> 'op';
      x := CASE WHEN k[1] = 'record' THEN CASE WHEN cardinality(k) = 1 THEN coalesce(r, 'null'::jsonb) ELSE r #> k[2:] END END;
      IF o = 'exists' THEN y := x IS NOT NULL;
      ELSIF o = 'missing' THEN y := x IS NULL;
      ELSIF x IS NULL THEN y := false;
      ELSIF o IN ('past', 'future', 'past_within', 'future_within') THEN
        v := x #>> '{}';
        e := CASE jsonb_typeof(x) WHEN 'string' THEN                          -- core_epoch's own check, written out: keep the two the same
               CASE WHEN v ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$'
                     AND substr(v, 18, 2) <> '60' AND pg_input_is_valid(v, 'timestamptz') THEN extract(epoch FROM v::timestamptz) END
             WHEN 'number' THEN public.core_epoch(b::json #> k[2:]) END;
        y := coalesce(CASE o WHEN 'past' THEN e <= now_s WHEN 'future' THEN e > now_s
                             WHEN 'past_within' THEN e <= now_s AND e >= now_s - (i ->> 'value')::numeric
                             ELSE e > now_s AND e <= now_s + (i ->> 'value')::numeric END, false);
      ELSIF o = 'in' AND jsonb_typeof(i -> 'value') = 'array' AND jsonb_typeof(x) NOT IN ('array', 'object') THEN y := (i -> 'value') @> x;
      ELSE y := public.core_cmp(o, x, i -> 'value'); END IF;
    END IF;
    IF j = 'all' AND NOT y THEN RETURN false; END IF;
    IF j = 'any' AND y THEN RETURN true; END IF;
  END LOOP;
  RETURN j = 'all';
END$$;
REVOKE ALL ON FUNCTION core_when_rec(jsonb, text, jsonb, timestamptz) FROM PUBLIC;

-- step 88: the fact kind a where needs on every record it matches: an "exists" on record.facts.<kind>[.<field>] among the conditions
-- of its top-level "all". Such a record holds a fact of that kind (core_rec_facts reads the newest one the caller may read; with none,
-- the path is missing), so a record without any fact of it is no match and need not be judged. NULL when there is none.
CREATE OR REPLACE FUNCTION core_where_needs_fact(w jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT min(split_part(e ->> 'path', '.', 3))
    FROM jsonb_array_elements(CASE WHEN jsonb_typeof(w) = 'object' AND jsonb_typeof(w -> 'all') = 'array' THEN w -> 'all' ELSE '[]'::jsonb END) e
   WHERE jsonb_typeof(e) = 'object' AND NOT (e ? 'all' OR e ? 'any') AND e ->> 'op' = 'exists' AND e ->> 'path' LIKE 'record.facts.%'
     AND split_part(e ->> 'path', '.', 3) <> ''
$$;
REVOKE ALL ON FUNCTION core_where_needs_fact(jsonb) FROM PUBLIC;

CREATE OR REPLACE FUNCTION core_find(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                          below bigint, up boolean, lim int, scan int)
RETURNS TABLE (id uuid, seq bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[]; rid uuid[] := '{}'; rs bigint[] := '{}';
        bx uuid[]; bs bigint[]; p int := 1; blk int; slow boolean := false;
        fk text[] := public.core_where_fact_kinds(cond); res text[];   -- step 63: the fact kinds the where reads (record.facts.<kind>)
        ofld text := CASE WHEN kind IS NOT NULL AND words IS NULL AND cond IS NOT NULL THEN public.core_order_field(kind, cond) END;   -- step 64
        fx text := public.core_where_needs_fact(cond);   -- step 88: a fact kind the where needs on every match, or NULL
        tm boolean := current_setting('core.timing', true) = 'on'; t0 timestamptz := clock_timestamp();   -- step 91: its steps timed
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(scan, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))   -- C16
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
  IF tm THEN PERFORM public.core_timing_add('core_find.keys', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  -- the candidates: per key the next `scan` entries past the cursor, read from the index in its own direction (two statements: an
  -- ORDER BY over a CASE would sort), one per node (DISTINCT ON seq), merged, the first `scan` in order
  IF ofld IS NOT NULL THEN   -- step 64: the where bounds a field the kind's Type lists: its index range is the candidates (70-order-index.sql)
    SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
      FROM public.core_order_cands(kind, ofld, cond, below, up, scan) WITH ORDINALITY o(seq, node, i);
  ELSIF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq > below ORDER BY g.seq LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) ORDER BY q.seq LIMIT scan)   -- step 98: the queue (88)
        ) y
        ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq < below ORDER BY g.seq DESC LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) ORDER BY q.seq DESC LIMIT scan)   -- step 98: the queue (88)
        ) y
        ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF fx IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE (f.body ->> 'kind') = fx LIMIT 4096) q) < 4096 THEN
    -- step 92: few facts of the kind the where needs (counted in fact_kind_node, at most 4096 read): the same candidates as the walk
    -- below, reached from those facts' nodes (search_idx_node) instead of every entry of t1 under each key: the same keys, term,
    -- cursor and other terms (each judged under its own key), one per seq, the first `scan` in order. Then the same filters
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM ((
        SELECT DISTINCT ON (s.seq) s.seq, s.node FROM (SELECT DISTINCT f.node FROM public.fact f WHERE (f.body ->> 'kind') = fx) fn
          JOIN public.search_idx s ON s.node = fn.node
         WHERE s.key = ANY (ks) AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = s.key AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan)
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq LIMIT scan)   -- step 98: the queue (88)
        ) y ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM ((
        SELECT DISTINCT ON (s.seq) s.seq, s.node FROM (SELECT DISTINCT f.node FROM public.fact f WHERE (f.body ->> 'kind') = fx) fn
          JOIN public.search_idx s ON s.node = fn.node
         WHERE s.key = ANY (ks) AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = s.key AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan)
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq DESC LIMIT scan)   -- step 98: the queue (88)
        ) y ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF up THEN
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq LIMIT scan)   -- step 98: the queue (88)
        ) y
      ORDER BY y.seq LIMIT scan) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq DESC LIMIT scan)   -- step 98: the queue (88)
        ) y
      ORDER BY y.seq DESC LIMIT scan) x;
  END IF;
  IF tm THEN PERFORM public.core_timing_add('core_find.cands', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  IF cn IS NULL THEN RETURN; END IF;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  -- the filters, from the front, a block of the candidates at a time (2 x lim, at least 32, doubling), until lim match (step 60: before,
  -- every candidate was judged whatever lim was). Each filter judges one candidate on its own, so the first lim that pass are the ones
  -- one statement over them all answered. The where comes last and reads the record as b2_json does, parsed once; the straight cast is
  -- tried first, and where a record starts with { and is no jsonb the block runs again with b2_json itself on each (slow), as
  -- core_find_sorted does. node_end is read under core_owner's wall, as core_ended_at read it here
  blk := greatest(2 * least(lim, cardinality(cn)), 32);
  WHILE p <= cardinality(cn) AND cardinality(rid) < lim LOOP
    BEGIN
      SELECT array_agg(z.x ORDER BY z.i), array_agg(z.s ORDER BY z.i) INTO bx, bs FROM (
        SELECT k.x, k.s, k.i FROM (
          SELECT c.x, c.s, c.i, v.body, a.chg FROM unnest(cn[p:p + blk - 1], cs[p:p + blk - 1]) WITH ORDINALITY c(x, s, i), public.core_access(cn[p:p + blk - 1]) a, public.node v
           WHERE a.id = c.x AND v.id = c.x
             AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
             AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                            AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
             AND (ended OR NOT EXISTS (SELECT 1 FROM public.node_end d WHERE d.node = c.x))          -- an ended node only with ended=1
          OFFSET 0) k
         WHERE cond IS NULL OR public.core_when_rec(public.core_rec_facts(
                 CASE WHEN slow THEN public.b2_json(k.body) WHEN left(ltrim(k.body), 1) = '{' THEN k.body::jsonb END, k.x, fk, k.chg, res), k.body, cond, now())
         ORDER BY k.i LIMIT lim - cardinality(rid)) z;
    EXCEPTION WHEN data_exception OR program_limit_exceeded THEN
      IF slow THEN RAISE; END IF;
      slow := true; CONTINUE;
    END;
    rid := rid || bx; rs := rs || bs; p := p + blk; blk := 2 * least(blk, cardinality(cn));
  END LOOP;
  IF tm THEN PERFORM public.core_timing_add('core_find.filter', extract(epoch FROM clock_timestamp() - t0) * 1000); END IF;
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
-- h DESC, e DESC NULLS LAST, v COLLATE "C" DESC, seq DESC (each flipped when up), the first lim.
-- Step 59 (sorted find speed): the same answers, in two passes. (1) Every candidate's order key from ONE parse of its record (two
-- only when a record of the set starts with { and is no jsonb). (2) From the front of the order (a bounded sort of the keys), the
-- filters (core_access, inside, held, ended, cond) on a block at a time (2 x lim, at least 32, doubling) until lim match: each
-- filter judges one candidate on its own, so the first lim that pass are the ones the one-statement body answered. Before: every
-- candidate was judged and its record parsed ~5 times.
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[];
        sx uuid[]; ss bigint[]; sh boolean[]; se numeric[]; sv text[]; cnt int; p int := 1; blk int; got int := 0; hit int[]; ord int[]; ox uuid[]; stp int; slow boolean := false;
        fk text[] := public.core_where_fact_kinds(cond); res text[];   -- step 63: the fact kinds the where reads (record.facts.<kind>)
        ofld text := CASE WHEN kind IS NOT NULL AND words IS NULL AND cond IS NOT NULL THEN public.core_order_field(kind, cond) END;   -- step 64
        wx uuid[]; we numeric[]; wq bigint[]; wn int; wcap int; ce numeric[];   -- step 104: the walk by last write, through node_head_kind_at (kind, at, seq)
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(most, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))   -- C16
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
  -- step 104: ordered by last write (f NULL), of a kind, with no words and no field range, past no cursor or a last-write one: the
  -- nodes' heads walked in that order (node_head_kind_at: kind, at, then seq, the sort's own key; a head's at and seq are its node's,
  -- written with it), at most 20 x lim of them past the cursor; those with an
  -- entry of the kind's term under a key the caller reads by (the same ks, t1 and more, each judged under its own key, one per node)
  -- are the candidates in the sort's order; then the same filters, the first lim. Answered when lim match or the walk reached the
  -- end of the nodes; else the whole set is sorted as before. A node's entries carry its seq (47-find.sql), so the order is the same.
  IF f IS NULL AND words IS NULL AND kind IS NOT NULL AND ofld IS NULL
     AND (ah IS NULL OR (ah AND ae IS NOT NULL AND coalesce(av, '') = '' AND aseq IS NOT NULL))
     AND EXISTS (SELECT 1 FROM public.core_search_fill fl WHERE fl.done)
     AND EXISTS (SELECT 1 FROM public.core_setting hs WHERE hs.key = 'node_head_filled') THEN   -- every node has its head (the fill's
    wcap := 20 * lim;                                                   -- setting, written by core_owner only after its read-back)
    IF up THEN
      SELECT array_agg(w.id ORDER BY w.at, w.seq), array_agg(extract(epoch FROM w.at) ORDER BY w.at, w.seq), array_agg(w.seq ORDER BY w.at, w.seq),
             count(*) INTO wx, we, wq, wn FROM (
        SELECT h.node AS id, h.seq, h.at FROM public.node_head h
         WHERE h.kind = core_find_sorted.kind
           AND (ae IS NULL OR (h.at >= to_timestamp(ae::float8) - interval '1 millisecond' AND (extract(epoch FROM h.at), h.seq) > (ae, aseq)))
         ORDER BY h.at, h.seq LIMIT wcap + 1) w;
    ELSE
      SELECT array_agg(w.id ORDER BY w.at DESC, w.seq DESC), array_agg(extract(epoch FROM w.at) ORDER BY w.at DESC, w.seq DESC),
             array_agg(w.seq ORDER BY w.at DESC, w.seq DESC), count(*) INTO wx, we, wq, wn FROM (
        SELECT h.node AS id, h.seq, h.at FROM public.node_head h
         WHERE h.kind = core_find_sorted.kind
           AND (ae IS NULL OR (h.at <= to_timestamp(ae::float8) + interval '1 millisecond' AND (extract(epoch FROM h.at), h.seq) < (ae, aseq)))
         ORDER BY h.at DESC, h.seq DESC LIMIT wcap + 1) w;
    END IF;
    -- a block of the walked nodes at a time (2 x lim, at least 32, doubling): their entries, then the filters, until lim match
    IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
    blk := greatest(2 * lim, 32); sx := '{}'; ss := '{}'; se := '{}';
    WHILE p <= coalesce(wn, 0) AND cardinality(sx) < lim LOOP
      SELECT array_agg(c.x ORDER BY c.i), array_agg(c.q ORDER BY c.i), array_agg(c.e ORDER BY c.i) INTO cn, cs, ce FROM (
        -- visible to the caller as the sort's candidates are: an entry (key, t1, node) under one of its keys (one probe of the key's
        -- index each), or the node queued under one of them with t1 among its terms (core_find_queued, step 98); no more terms here
        SELECT c.x, c.e, c.i, CASE WHEN EXISTS (SELECT 1 FROM unnest(ks) kq(id) JOIN public.search_idx s
                                                  ON s.key = kq.id AND s.term = t1 AND s.node = c.x WHERE s.seq IS NOT NULL)
                                     OR EXISTS (SELECT 1 FROM public.search_pending sp JOIN public.node qn ON qn.id = sp.node
                                                 WHERE sp.node = c.x AND sp.key = ANY (ks) AND t1 = ANY (public.core_index_terms(qn.body)))
                                   THEN c.s END AS q
          FROM unnest(wx[p:p + blk - 1], we[p:p + blk - 1], wq[p:p + blk - 1]) WITH ORDINALITY c(x, e, s, i)) c
       WHERE c.q IS NOT NULL;
      IF cn IS NOT NULL THEN
        hit := ARRAY(
          SELECT c.i FROM unnest(cn) WITH ORDINALITY c(x, i), public.core_access(cn) a, public.node nd
           WHERE a.id = c.x AND nd.id = c.x
             AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
             AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                            AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
             AND (ended OR public.core_ended_at(c.x) IS NULL)
             AND (cond IS NULL OR public.core_when_rec(public.core_rec_facts(public.b2_json(nd.body), c.x, fk, a.chg, res), nd.body, cond, now()))
           ORDER BY c.i LIMIT lim - cardinality(sx));
        sx := sx || ARRAY(SELECT cn[j] FROM unnest(hit) j); ss := ss || ARRAY(SELECT cs[j] FROM unnest(hit) j);
        se := se || ARRAY(SELECT ce[j] FROM unnest(hit) j);
      END IF;
      p := p + blk; blk := 2 * blk;
    END LOOP;
    IF cardinality(sx) >= lim OR coalesce(wn, 0) <= wcap THEN
      RETURN QUERY SELECT u.x, u.s, true, u.e, NULL::text FROM unnest(sx, ss, se) WITH ORDINALITY u(x, s, e, o) ORDER BY u.o;
      RETURN;
    END IF;
    cn := NULL; cs := NULL; hit := NULL; res := NULL; sx := NULL; ss := NULL; se := NULL; p := 1;
  END IF;
  -- the candidates: per key every entry of the set, one per node (DISTINCT ON seq), at most most + 1 read; past most, refused
  IF ofld IS NOT NULL THEN   -- step 64: the where bounds a field the kind's Type lists: its index range is the candidates (70-order-index.sql)
    SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
      FROM public.core_order_cands(kind, ofld, cond, NULL, true, most + 1) WITH ORDINALITY o(seq, node, i);
  ELSIF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g LIMIT most + 1) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q ORDER BY q.seq LIMIT most + 1)   -- step 98: the queue (88)
        ) y
      ORDER BY y.seq LIMIT most + 1) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         LIMIT most + 1) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q ORDER BY q.seq LIMIT most + 1)   -- step 98: the queue (88)
        ) y
      ORDER BY y.seq LIMIT most + 1) x;
  END IF;
  IF coalesce(cardinality(cn), 0) > most THEN
    RAISE EXCEPTION 'find: more than % candidates to sort', most USING ERRCODE = '54000';
  END IF;
  IF cn IS NULL THEN RETURN; END IF;
  -- (0) few of the set visible to the caller (fewer than 16 of 64 spread over it): the access check runs on the whole set first, as
  -- the step-54 body's did, and only what the caller may see is read on; else (2) judges block by block. The answer is the same
  -- either way, core_access judges each id on its own.
  IF cardinality(cn) > 256 THEN
    stp := cardinality(cn) / 64;
    IF (SELECT count(*) FROM public.core_access(ARRAY(SELECT c.x FROM unnest(cn) WITH ORDINALITY c(x, i) WHERE c.i % stp = 0))) < 16 THEN
      SELECT array_agg(c.x ORDER BY c.i), array_agg(c.s ORDER BY c.i) INTO cn, cs
        FROM unnest(cn, cs) WITH ORDINALITY c(x, s, i), public.core_access(cn) a WHERE a.id = c.x;
      IF cn IS NULL THEN RETURN; END IF;
    END IF;
  END IF;
  -- (1) the order key of every candidate: h, then e present (en) and e, then v, then seq, each coalesced so that one comparison of
  -- the five gives both the order and the place past the cursor; f NULL orders by the last write (node.at). j is the value at f,
  -- read from ONE parse of the record: h = j ->> is not NULL; v = j's text as ->> gives it (jt); e = core_epoch of the value as the
  -- json text has it. A string is the same string either way, so its epoch is core_epoch's own check and conversion written out
  -- here (a SQL function that calls a STABLE one is not inlined, and a call costs more than the check; keep the two the same):
  -- core_epoch's pattern is matched by mapping every digit to 9 and comparing with its 21 forms (7 fractions x Z, +hh:mm, -hh:mm),
  -- the same strings at a fraction of a regex's cost. A number is read from the json text with core_epoch itself (jsonb would write
  -- 1e3 as 1000); anything else has no epoch. The record is read as b2_json reads it: text whose first character after spaces is {
  -- and that is jsonb. The first try casts it straight (one parse); if any record of the set passes the { check and is no jsonb, the
  -- cast fails and the statement runs again with b2_json itself on each record, so the keys are b2_json's either way. The { check
  -- reads the first 64 characters only (the whole text only when those are all spaces). Each level is OFFSET 0: every value worked
  -- out once, and only for the candidates. The keys are kept as they come; (2) orders them
  LOOP
    BEGIN
      SELECT array_agg(m.x), array_agg(m.s), array_agg(m.h), array_agg(m.e), array_agg(m.v)   -- one aggregate: the same order in each
        INTO sx, ss, sh, se, sv FROM (
          SELECT k.x, k.s, k.h, k.e, k.v, k.e IS NOT NULL AS en, coalesce(k.e, 0) AS ec, coalesce(k.v, '') COLLATE "C" AS vc FROM (
            SELECT b.x, b.s, CASE WHEN f IS NULL THEN true ELSE b.jt IS NOT NULL END AS h,
                   CASE WHEN f IS NULL THEN extract(epoch FROM b.at)
                        WHEN b.jk = 'string'
                         AND translate(b.jt, '0123456789', '9999999999') IN (
                               '9999-99-99T99:99:99Z', '9999-99-99T99:99:99.9Z', '9999-99-99T99:99:99.99Z', '9999-99-99T99:99:99.999Z',
                               '9999-99-99T99:99:99.9999Z', '9999-99-99T99:99:99.99999Z', '9999-99-99T99:99:99.999999Z',
                               '9999-99-99T99:99:99+99:99', '9999-99-99T99:99:99.9+99:99', '9999-99-99T99:99:99.99+99:99',
                               '9999-99-99T99:99:99.999+99:99', '9999-99-99T99:99:99.9999+99:99', '9999-99-99T99:99:99.99999+99:99',
                               '9999-99-99T99:99:99.999999+99:99',
                               '9999-99-99T99:99:99-99:99', '9999-99-99T99:99:99.9-99:99', '9999-99-99T99:99:99.99-99:99',
                               '9999-99-99T99:99:99.999-99:99', '9999-99-99T99:99:99.9999-99:99', '9999-99-99T99:99:99.99999-99:99',
                               '9999-99-99T99:99:99.999999-99:99')
                         AND substr(b.jt, 18, 2) <> '60' AND pg_input_is_valid(b.jt, 'timestamptz')
                          THEN extract(epoch FROM b.jt::timestamptz)
                        WHEN b.jk = 'number' THEN public.core_epoch(b.body::json -> f) END AS e,
                   b.jt AS v
              FROM (SELECT j.x, j.s, j.at, j.body, j.j #>> '{}' AS jt, jsonb_typeof(j.j) AS jk FROM (
                      SELECT t.x, t.s, t.at, t.body,
                             CASE WHEN f IS NULL THEN NULL
                                  WHEN slow THEN public.b2_json(t.body) -> f
                                  WHEN left(ltrim(substr(t.body, 1, 64)), 1) = '{'
                                    OR (ltrim(substr(t.body, 1, 64)) = '' AND left(ltrim(t.body), 1) = '{') THEN t.body::jsonb -> f END AS j
                        FROM (SELECT c.x, c.s, n.at, n.body FROM unnest(cn, cs) c(x, s), public.node n WHERE n.id = c.x AND n.id = ANY (cn) OFFSET 0) t
                      OFFSET 0) j
                    OFFSET 0) b
            OFFSET 0) k) m
         WHERE ah IS NULL
            OR (up AND (m.h, m.en, m.ec, m.vc, m.s) > (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq))
            OR (NOT up AND (m.h, m.en, m.ec, m.vc, m.s) < (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq));
      EXIT;
    EXCEPTION WHEN OTHERS THEN
      IF slow THEN RAISE; END IF;
      slow := true;
    END;
  END LOOP;
  cnt := coalesce(cardinality(sx), 0);
  blk := greatest(2 * lim, 32);
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  -- (2) from the front of the order: the keys are sorted once for the first block (a bounded sort, no record read again) and once
  -- whole if a later block is needed; ox has the ids in that order. Then the filters on the block p .. p + blk - 1 of them,
  -- until lim match or none is left; the matches come out in order. No statement reads the candidate arrays by position per entry
  -- (each such read costs a copy of the array); they are matched by position instead.
  WHILE p <= cnt AND got < lim LOOP
    IF ord IS NULL OR cardinality(ord) < least(p + blk - 1, cnt) THEN
      ord := ARRAY(
        SELECT u.i FROM unnest(sh, se, sv, ss) WITH ORDINALITY u(h, e, v, s, i)
         ORDER BY CASE WHEN up THEN NOT u.h ELSE u.h END DESC, CASE WHEN up THEN u.e IS NULL ELSE u.e IS NOT NULL END DESC,
                  CASE WHEN up THEN -coalesce(u.e, 0) ELSE coalesce(u.e, 0) END DESC,
                  CASE WHEN up THEN NULL ELSE coalesce(u.v, '') COLLATE "C" END DESC, CASE WHEN up THEN coalesce(u.v, '') COLLATE "C" END,
                  CASE WHEN up THEN -u.s ELSE u.s END DESC
         LIMIT CASE WHEN ord IS NULL THEN blk ELSE cnt END);
      ox := ARRAY(SELECT s.x FROM unnest(ord) WITH ORDINALITY o(k, n), unnest(sx) WITH ORDINALITY s(x, k) WHERE s.k = o.k ORDER BY o.n);
    END IF;
    hit := ARRAY(
      SELECT c.i + p - 1
        FROM unnest(ox[p:p + blk - 1]) WITH ORDINALITY c(x, i), public.core_access(ox[p:p + blk - 1]) a, public.node nd
       WHERE a.id = c.x AND nd.id = c.x
         AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
         AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                        AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
         AND (ended OR public.core_ended_at(c.x) IS NULL)          -- an ended node only with ended=1
         AND (cond IS NULL OR public.core_when_rec(public.core_rec_facts(public.b2_json(nd.body), c.x, fk, a.chg, res), nd.body, cond, now()))
       ORDER BY c.i LIMIT lim - got);
    IF cardinality(hit) > 0 THEN
      RETURN QUERY SELECT u.x, u.s, u.h, u.e, u.v
                     FROM unnest(hit) WITH ORDINALITY j(n, o), unnest(ord) WITH ORDINALITY q(k, n),
                          unnest(sx, ss, sh, se, sv) WITH ORDINALITY u(x, s, h, e, v, k)
                    WHERE q.n = j.n AND u.k = q.k ORDER BY j.o;
    END IF;
    got := got + cardinality(hit); p := p + blk; blk := blk * 2;
  END LOOP;
END$$;

-- the two record writers go to core_rec, as 07-record.sql:73-85 does for node_rec and link_rec (one-transaction grants, then taken back);
-- core_rec grants EXECUTE on them to core_owner only
RESET ROLE; BEGIN; GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE; SET LOCAL ROLE core_owner; GRANT CREATE ON SCHEMA public TO core_rec;
ALTER FUNCTION core_end_rec(uuid, text, jsonb) OWNER TO core_rec; ALTER FUNCTION core_lapse_rec(uuid, uuid, smallint, timestamptz) OWNER TO core_rec;
SET LOCAL ROLE core_rec;   -- the new owner grants, after the ALTERs: a grant made before them would turn into core_rec's own entry
GRANT EXECUTE ON FUNCTION core_end_rec(uuid, text, jsonb), core_lapse_rec(uuid, uuid, smallint, timestamptz) TO core_owner;
SET LOCAL ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_rec; RESET ROLE; REVOKE core_rec FROM core_owner; COMMIT;
