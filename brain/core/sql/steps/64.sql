-- deploy/migrations/64.sql · step 63 -> 64 (core/sql/70-order-index.sql, 55-end.sql): an index of the fields a kind's Type lists in
-- list_orders, made empty (expand, then fill, like step 36). New: tables order_idx (node, field, kind, seq, e, s, x) with three partial
-- indexes (kind, field, e|s|x) INCLUDE (seq, node) and order_fill (kind, upto, done), owner only; internal functions (no grant)
-- order_idx_node (the body of step 65's trigger; no trigger here), core_order_type, core_order_list, core_order_fields,
-- core_order_kind, core_order_rows, core_order_drop, core_order_fill, core_order_bounds, core_order_field, core_order_cands. core_find
-- and core_find_sorted take their candidates from a kind's range only once its fill is done; every filter is as before, so the answers
-- are the same records. Same signatures and grants. nodata: nothing stored is written, no kind is filled by this step (core_order_fill
-- has no caller) and no trigger is made, so no write touches order_idx or order_fill. Code of step 56 on runs on it unchanged.
-- Corrected in place 13 Dec 2026 (production is at 63; only stands have 64): order_idx has no key into node. The production core-steps
-- check refused the first text as nodata: a foreign key into node adds internal RI trigger entries on node, so node's own catalog
-- entry differed ("replaced 64 9 03917c9a" = r:public.node, a table: not a kind, no restore text), and the new key refers to an
-- existing relation ("new objects of a kind not allowed 1"). order_idx_node now drops a record's entries on its delete instead
-- (step 65's trigger fires on DELETE too), under the kind's shared lock, as the cascade did. The tables stay owner only (no grant).
-- With no key, core_order_cands reads past an entry whose node is gone, and core_order_idx_check (deploy/bin/verify) counts them.
-- Undo: the step-63 bodies of core_find and core_find_sorted (core/sql/55-end.sql at step 63), then DROP FUNCTION order_idx_node and
-- the core_order_* functions; DROP TABLE order_idx, order_fill.
-- from_sql: 39d68f2bfded44d0
-- compat_min: 56
SET ROLE core_owner;

CREATE TABLE order_idx (
  node  uuid NOT NULL,                     -- no key into node (as node_end): node_order_idx drops a record's entries when it goes
  field text NOT NULL,
  kind  text NOT NULL,
  seq   bigint NOT NULL,
  e     numeric,
  s     text COLLATE "C",
  x     numeric,
  PRIMARY KEY (node, field)
);
CREATE INDEX order_idx_e ON order_idx (kind, field, e) INCLUDE (seq, node) WHERE e IS NOT NULL;
CREATE INDEX order_idx_s ON order_idx (kind, field, s) INCLUDE (seq, node) WHERE s IS NOT NULL;
CREATE INDEX order_idx_x ON order_idx (kind, field, x) INCLUDE (seq, node) WHERE x IS NOT NULL;
ALTER TABLE order_idx ENABLE ROW LEVEL SECURITY; ALTER TABLE order_idx FORCE ROW LEVEL SECURITY;   -- owner only, like search_idx
CREATE TABLE order_fill (
  kind text PRIMARY KEY,
  upto uuid,
  done boolean NOT NULL DEFAULT false
);
ALTER TABLE order_fill ENABLE ROW LEVEL SECURITY; ALTER TABLE order_fill FORCE ROW LEVEL SECURITY;

-- the name of the Type r (a parsed body) is, when node n is at the operator's key type:<name>; else NULL
CREATE FUNCTION core_order_type(n uuid, r jsonb) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT r ->> 'name' WHERE r ->> 'kind' = 'Type' AND jsonb_typeof(r -> 'name') = 'string' AND length(r ->> 'name') BETWEEN 1 AND 94
     AND public.core_operator() IS NOT NULL AND n = public.core_key_id_of(public.core_operator(), 'type:' || (r ->> 'name'))
$$;

-- the field names a parsed Type body lists in list_orders, sorted, once each ('{}' when none)
CREATE FUNCTION core_order_list(r jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(SELECT DISTINCT f.v ->> 0 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(r -> 'list_orders') = 'array' THEN r -> 'list_orders'
                                                                       ELSE '[]'::jsonb END) f(v)
                WHERE jsonb_typeof(f.v) = 'string' AND (f.v ->> 0) ~ '^[A-Za-z_][A-Za-z0-9_]{0,63}$' ORDER BY 1)
$$;

-- the fields the Type at the operator's key type:<k> lists in list_orders, whoever wrote it ('{}' when none)
CREATE FUNCTION core_order_fields(k text) RETURNS text[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT public.core_order_list(t.r) FROM (SELECT n.id, public.b2_json(n.body) AS r FROM public.node n
                     WHERE k IS NOT NULL AND length(k) BETWEEN 1 AND 94 AND public.core_operator() IS NOT NULL
                       AND n.id = public.core_key_id_of(public.core_operator(), 'type:' || k)) t
                    WHERE public.core_order_type(t.id, t.r) = k), '{}'::text[])
$$;

-- the kind a body is indexed under, as core_find_terms names it ('#kind:<kind>'), or NULL
CREATE FUNCTION core_order_kind(r jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN jsonb_typeof(r -> 'kind') = 'string' AND length(r ->> 'kind') BETWEEN 1 AND 94 THEN r ->> 'kind' END
$$;

-- the entries of one record: r its parsed body (b2_json), b its text, fs the fields; a field whose value is no string or number has none
CREATE FUNCTION core_order_rows(n uuid, q bigint, b text, r jsonb, k text, fs text[])
RETURNS TABLE (node uuid, field text, kind text, seq bigint, e numeric, s text, x numeric) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT n, f, k, q,
         CASE jsonb_typeof(r -> f)
           WHEN 'string' THEN CASE WHEN (r ->> f) ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$'
                                    AND substr(r ->> f, 18, 2) <> '60' AND pg_input_is_valid(r ->> f, 'timestamptz')
                               THEN extract(epoch FROM (r ->> f)::timestamptz) END      -- core_when_rec's own reading: keep the two the same
           WHEN 'number' THEN public.core_epoch(b::json #> ARRAY[f]) END,
         CASE WHEN jsonb_typeof(r -> f) = 'string' THEN r ->> f END,
         CASE WHEN jsonb_typeof(r -> f) = 'number' THEN (r -> f)::numeric END
    FROM unnest(fs) f WHERE jsonb_typeof(r -> f) IN ('string', 'number')
$$;

-- the entries of the kinds ks and their order_fill entries gone: those kinds are read the old way until a fill covers them again. Rows changed.
CREATE FUNCTION core_order_drop(ks text[]) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d bigint; f bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(20261211, h) FROM (SELECT DISTINCT hashtext(k) AS h FROM unnest(ks) k ORDER BY 1) x;
  DELETE FROM public.order_idx WHERE kind = ANY (ks); GET DIAGNOSTICS d = ROW_COUNT;
  DELETE FROM public.order_fill WHERE kind = ANY (ks); GET DIAGNOSTICS f = ROW_COUNT;
  RETURN d + f;
END$$;

-- a record's entries made again (its body was written), for a kind with an order_fill entry; a Type at its kind's key whose list_orders
-- (or name) changed drops its kind's index (core_order_drop), and its old name's when it left it; a record deleted drops its entries
CREATE FUNCTION order_idx_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r jsonb; k text; o jsonb; k0 text; tn text; tn0 text; fs text[];
BEGIN
  -- a deleted record's entries go with it (the key into node did this; such a key alters node's own catalog entry, which
  -- the nodata check refuses); a fill batch of its kind in flight finishes first, so the delete sees that batch's entries
  IF TG_OP = 'DELETE' THEN
    k0 := public.core_order_kind(public.b2_json(OLD.body));
    PERFORM pg_advisory_xact_lock_shared(20261211, hashtext(k0)) WHERE k0 IS NOT NULL;
    DELETE FROM public.order_idx WHERE node = OLD.id;
    RETURN NULL;
  END IF;
  r := public.b2_json(NEW.body); k := public.core_order_kind(r);
  tn := public.core_order_type(NEW.id, r);
  IF TG_OP = 'UPDATE' THEN o := public.b2_json(OLD.body); k0 := public.core_order_kind(o); tn0 := public.core_order_type(OLD.id, o); END IF;
  IF tn IS NOT NULL AND (tn IS DISTINCT FROM tn0 OR public.core_order_list(r) IS DISTINCT FROM public.core_order_list(o)) THEN
    PERFORM public.core_order_drop(ARRAY[tn]);
  END IF;
  IF tn0 IS NOT NULL AND tn0 IS DISTINCT FROM tn THEN PERFORM public.core_order_drop(ARRAY[tn0]); END IF;
  -- a fill batch of either kind in flight finishes first, and the next one reads this body once it commits
  PERFORM pg_advisory_xact_lock_shared(20261211, h) FROM (SELECT DISTINCT hashtext(x) AS h FROM unnest(ARRAY[k, k0]) x WHERE x IS NOT NULL ORDER BY 1) y;
  IF TG_OP = 'UPDATE' THEN DELETE FROM public.order_idx WHERE node = NEW.id; END IF;
  IF k IS NOT NULL AND EXISTS (SELECT 1 FROM public.order_fill f WHERE f.kind = k) THEN
    fs := public.core_order_fields(k);
    IF cardinality(fs) > 0 THEN
      INSERT INTO public.order_idx (node, field, kind, seq, e, s, x) SELECT * FROM public.core_order_rows(NEW.id, NEW.seq, NEW.body, r, k, fs)
        ON CONFLICT DO NOTHING;
    END IF;
  END IF;
  RETURN NULL;
END$$;

-- deploy/bin/verify's check (core_report.verify_report runs every core_*check): order_idx entries whose node is gone, 0 when none.
-- node_order_idx removes them on a delete; a TRUNCATE or a replica-mode restore skips it (core_order_cands reads past them anyway)
CREATE FUNCTION core_order_idx_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.order_idx o WHERE NOT EXISTS (SELECT 1 FROM public.node v WHERE v.id = o.node)
$$;
REVOKE ALL ON FUNCTION core_order_idx_check() FROM PUBLIC;

-- the fill of kind k: the entries of the next lim nodes by id past order_fill's upto (it writes the kind's order_fill entry on its first
-- batch, so writes keep the kind's entries from then on), and done once a batch reads fewer than lim nodes. Returns the entries it wrote, 0 when a
-- write of the kind has its lock (the fill yields: call again later) or k's Type lists no field, NULL once done. Resumable and
-- idempotent: a batch commits with its upto; a batch again writes nothing twice. No caller yet (header, 5).
CREATE FUNCTION core_order_fill(k text, lim int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE fs text[]; pos uuid; fin boolean; ns uuid[]; i bigint;
BEGIN
  IF k IS NULL OR length(k) NOT BETWEEN 1 AND 94 OR coalesce(lim, 0) < 1 THEN RETURN 0; END IF;
  IF NOT pg_try_advisory_xact_lock(20261211, hashtext(k)) THEN RETURN 0; END IF;
  fs := public.core_order_fields(k);
  IF cardinality(fs) = 0 THEN RETURN 0; END IF;
  SELECT f.upto, f.done INTO pos, fin FROM public.order_fill f WHERE f.kind = k;
  IF fin THEN RETURN NULL; END IF;
  ns := ARRAY(SELECT n.id FROM public.node n WHERE pos IS NULL OR n.id > pos ORDER BY n.id LIMIT lim);
  INSERT INTO public.order_idx (node, field, kind, seq, e, s, x)
    SELECT o.* FROM (SELECT n.id, n.seq, n.body, public.b2_json(n.body) AS r FROM public.node n WHERE n.id = ANY (ns) OFFSET 0) t,
         LATERAL public.core_order_rows(t.id, t.seq, t.body, t.r, k, fs) o
     WHERE public.core_order_kind(t.r) = k
    ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS i = ROW_COUNT;
  INSERT INTO public.order_fill (kind, upto, done) VALUES (k, ns[cardinality(ns)], coalesce(cardinality(ns), 0) < lim)
    ON CONFLICT (kind) DO UPDATE SET upto = EXCLUDED.upto, done = EXCLUDED.done;
  IF coalesce(cardinality(ns), 0) < lim THEN RETURN NULL; END IF;
  RETURN i;
END$$;

-- true when one where item bounds its field (core_order_field says how)
CREATE FUNCTION core_order_bounds(i jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT jsonb_typeof(i) = 'object' AND coalesce(i ->> 'path', '') ~ '^record[.][A-Za-z_][A-Za-z0-9_]{0,63}$'
     AND (i ->> 'op' IN ('past', 'future')
          OR (i ->> 'op' IN ('past_within', 'future_within') AND jsonb_typeof(i -> 'value') = 'number')
          OR (i ->> 'op' IN ('lt', 'le', 'gt', 'ge') AND jsonb_typeof(i -> 'value') IN ('string', 'number')))
$$;

-- the field of the where's top-level `all` that bounds a field kind k's Type lists (the first such item's), or NULL, also while kind
-- k is not done (order_fill): then find reads its candidates as before. An item bounds when its path is record.<field> and its op is past, future, past_within or future_within
-- (with a number), or lt, le, gt or ge with a string or a number. record.facts is never one (step 63 reads it from the facts).
CREATE FUNCTION core_order_field(k text, w jsonb) RETURNS text LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT i.f FROM (SELECT substr(a.v ->> 'path', 8) AS f, a.o FROM jsonb_array_elements(CASE WHEN jsonb_typeof(w -> 'all') = 'array' THEN w -> 'all'
                                                                                            ELSE '[]'::jsonb END) WITH ORDINALITY a(v, o)
                    WHERE public.core_order_bounds(a.v)) i
   WHERE i.f <> 'facts' AND i.f = ANY (public.core_order_fields(k))
     AND EXISTS (SELECT 1 FROM public.order_fill d WHERE d.kind = k AND d.done) ORDER BY i.o LIMIT 1
$$;

-- the candidates of kind k whose field f is inside every bound the where's top-level `all` puts on it: by seq (up: ascending), past
-- `below` when given, at most n. A superset of the records the where matches; core_when_rec still judges each.
CREATE FUNCTION core_order_cands(k text, f text, w jsonb, below bigint, up boolean, n int)
RETURNS TABLE (seq bigint, node uuid) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE i jsonb; o text; v jsonb; now_s numeric := extract(epoch FROM now()); t text;
BEGIN
  -- each bound is a fixed fragment and each value a literal of its own type (format %s of a numeric, %L of a string): no text of the
  -- where becomes SQL; the plan sees the bounds, so the range is one index read
  -- an entry whose node is gone (no key into node: a TRUNCATE or a replica-mode restore skips node_order_idx) is not a candidate
  t := format('SELECT o.seq, o.node FROM public.order_idx o WHERE o.kind = %L AND o.field = %L'
              ' AND EXISTS (SELECT 1 FROM public.node v WHERE v.id = o.node)', k, f);
  FOR i IN SELECT a FROM jsonb_array_elements(w -> 'all') a LOOP
    CONTINUE WHEN NOT public.core_order_bounds(i) OR i ->> 'path' <> 'record.' || f;
    o := i ->> 'op'; v := i -> 'value';
    t := t || CASE o
      WHEN 'past' THEN format(' AND o.e <= %s', now_s)
      WHEN 'future' THEN format(' AND o.e > %s', now_s)
      WHEN 'past_within' THEN format(' AND o.e <= %s AND o.e >= %s', now_s, now_s - v::numeric)
      WHEN 'future_within' THEN format(' AND o.e > %s AND o.e <= %s', now_s, now_s + v::numeric)
      ELSE CASE WHEN jsonb_typeof(v) = 'string'
                THEN format(' AND o.s %s %L COLLATE "C"', CASE o WHEN 'lt' THEN '<' WHEN 'le' THEN '<=' WHEN 'gt' THEN '>' ELSE '>=' END, v #>> '{}')
                ELSE format(' AND o.x %s %s', CASE o WHEN 'lt' THEN '<' WHEN 'le' THEN '<=' WHEN 'gt' THEN '>' ELSE '>=' END, v::numeric) END END;
  END LOOP;
  t := t || CASE WHEN below IS NULL THEN '' WHEN up THEN format(' AND o.seq > %s', below) ELSE format(' AND o.seq < %s', below) END
       || CASE WHEN up THEN ' ORDER BY o.seq' ELSE ' ORDER BY o.seq DESC' END || format(' LIMIT %s', greatest(coalesce(n, 1), 1));
  RETURN QUERY EXECUTE t;
END$$;
REVOKE ALL ON FUNCTION core_order_type(uuid, jsonb), core_order_list(jsonb), core_order_fields(text), core_order_kind(jsonb), core_order_rows(uuid, bigint, text, jsonb, text, text[]),
  core_order_drop(text[]), core_order_fill(text, int), core_order_field(text, jsonb), core_order_bounds(jsonb), core_order_cands(text, text, jsonb, bigint, boolean, int) FROM PUBLIC;

-- core_find and core_find_sorted as core/sql/55-end.sql has them at step 64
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
  -- the candidates: per key the next `scan` entries past the cursor, read from the index in its own direction (two statements: an
  -- ORDER BY over a CASE would sort), one per node (DISTINCT ON seq), merged, the first `scan` in order
  IF ofld IS NOT NULL THEN   -- step 64: the where bounds a field the kind's Type lists: its index range is the candidates (70-order-index.sql)
    SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
      FROM public.core_order_cands(kind, ofld, cond, below, up, scan) WITH ORDINALITY o(seq, node, i);
  ELSIF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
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
  -- the candidates: per key every entry of the set, one per node (DISTINCT ON seq), at most most + 1 read; past most, refused
  IF ofld IS NOT NULL THEN   -- step 64: the where bounds a field the kind's Type lists: its index range is the candidates (70-order-index.sql)
    SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
      FROM public.core_order_cands(kind, ofld, cond, NULL, true, most + 1) WITH ORDINALITY o(seq, node, i);
  ELSIF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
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
