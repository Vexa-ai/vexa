-- What         each record's place in a sorted list is kept under each key it can be read by: sort_key takes the place of sort_entry,
--              with one more entry a key for the time of the last write. Lists and bounded finds read the caller's keys
-- Rows         the step writes no row, and drops no table: sort_entry keeps its rows, read by nothing; a record that goes takes its
--              own. sort_key is made from records by the fill that runs beside the work (core_search_drain). Its first call makes the
--              row of sort_key_fill
--              and starts every kind of sort_kind anew; until then, and until each is done, the lists read the slower way, with the
--              same answers. The fill runs whatever fills_on says: a list by a listed field of more records than a sort may take is
--              refused until it ends. lists_fill_on is its own stop
-- Access       nobody sees more or less. sort_key has no policy and no grant: only the owner's functions read it, and every list
--              still ends with the access check
-- Way back     the program of step 146 runs on this: it calls core_find and core_find_sorted, whose names and answers are the same
-- locks_shared: node link closure
-- from_sql: 3770ab8cbcd3f837
-- compat_min: 56
SET ROLE core_owner;

CREATE TABLE sort_key (
  key   uuid NOT NULL,
  node  uuid NOT NULL,
  field text NOT NULL,
  kind  text NOT NULL,
  seq   bigint NOT NULL,
  e     numeric,
  v     text COLLATE "C",
  is_text boolean NOT NULL,
  x     numeric,
  state smallint NOT NULL DEFAULT 0,
  PRIMARY KEY (key, node, field)
);
CREATE INDEX sort_key_o ON sort_key (key, kind, field, state, (v IS NOT NULL), (e IS NOT NULL), coalesce(e, 0), coalesce(left(v, 200), ''), seq);
CREATE INDEX sort_key_t ON sort_key (key, kind, field, state, left(v, 200)) INCLUDE (seq, node) WHERE is_text;
CREATE INDEX sort_key_x ON sort_key (key, kind, field, state, x) INCLUDE (seq, node) WHERE x IS NOT NULL;
-- a key's records newest first by seq alone, of any kind: the order of a find with words. seq never changes, node.at is when the writing
-- transaction began, so the last write's order is not this one
CREATE INDEX sort_key_s ON sort_key (key, state, seq) INCLUDE (node) WHERE field = '';
CREATE INDEX sort_key_node ON sort_key (node);
ALTER TABLE sort_key ENABLE ROW LEVEL SECURITY;
 ALTER TABLE sort_key FORCE ROW LEVEL SECURITY;
CREATE TABLE sort_key_fill (upto uuid, done boolean NOT NULL);
ALTER TABLE sort_key_fill ENABLE ROW LEVEL SECURITY;
 ALTER TABLE sort_key_fill FORCE ROW LEVEL SECURITY;

DROP FUNCTION core_order_cands(text, text, jsonb, bigint, boolean, int);
DROP FUNCTION core_find_walk(text, text, boolean, numeric, text, bigint, boolean, int);
DROP FUNCTION core_order_idx_repair();
DROP FUNCTION core_order_idx_check();
DROP FUNCTION core_order_idx_diff();
DROP FUNCTION core_order_idx_rebuilt();

-- the entries of record n under the keys ks, from the record already read: its body parsed (r) and its kind (kd)
CREATE FUNCTION core_sort_rows_of(n uuid, sq bigint, t timestamptz, body text, r jsonb, kd text, ks uuid[])
RETURNS TABLE (key uuid, node uuid, field text, kind text, seq bigint, e numeric, v text, is_text boolean, x numeric) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE fs text[];
BEGIN
  IF kd IS NULL OR cardinality(ks) = 0 THEN RETURN; END IF;
  RETURN QUERY SELECT k.id, n, ''::text, kd, sq, extract(epoch FROM t), NULL::text, false, NULL::numeric FROM unnest(ks) k(id);
  SELECT f.fields INTO fs FROM public.sort_kind f WHERE f.kind = kd;
  IF fs IS NOT NULL THEN
    RETURN QUERY SELECT k.id, o.* FROM public.core_order_rows(n, sq, body, r, kd, fs) o, unnest(ks) k(id);
  END IF;
END$$;

CREATE OR REPLACE FUNCTION core_sort_rows(n uuid, ks uuid[])
RETURNS TABLE (key uuid, node uuid, field text, kind text, seq bigint, e numeric, v text, is_text boolean, x numeric) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT o.* FROM (SELECT d.id, d.seq, d.at, d.body, public.b2_json(d.body) AS r FROM public.node d WHERE d.id = n OFFSET 0) b,
         LATERAL public.core_sort_rows_of(b.id, b.seq, b.at, b.body, b.r, public.core_order_kind(b.r), ks) o
$$;

CREATE OR REPLACE FUNCTION core_order_drop(ks text[]) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d bigint; f bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(20261211, h) FROM (SELECT DISTINCT hashtext(k) AS h FROM unnest(ks) k ORDER BY 1) x;
  IF public.core_heads_filled() THEN
    DELETE FROM public.sort_key s USING public.node_head h
     WHERE h.kind = ANY (ks) AND s.node = h.node AND s.kind = ANY (ks) AND s.field <> '';
  ELSE
    DELETE FROM public.sort_key s WHERE s.kind = ANY (ks) AND s.field <> '';
  END IF;
  GET DIAGNOSTICS d = ROW_COUNT;
  DELETE FROM public.sort_kind WHERE kind = ANY (ks); GET DIAGNOSTICS f = ROW_COUNT;
  RETURN d + f;
END$$;

CREATE OR REPLACE FUNCTION order_idx_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r jsonb; k text; o jsonb; k0 text; tn text; tn0 text; fs text[]; ts text[] := '{}'; ts0 text[] := '{}';
BEGIN
  -- a deleted record's entries go with it (the key into node did this; such a key alters node's own catalog entry, which
  -- the nodata check refuses); a fill batch of its kind in flight finishes first, so the delete sees that batch's entries
  IF TG_OP = 'DELETE' THEN
    o := public.b2_json(OLD.body); k0 := public.core_order_kind(o); tn0 := public.core_order_named(OLD.id, o);
    IF tn0 IS NOT NULL THEN PERFORM public.core_order_drop(ARRAY[tn0]); END IF;
    PERFORM pg_advisory_xact_lock_shared(20261211, hashtext(k0)) WHERE k0 IS NOT NULL;
    DELETE FROM public.sort_key WHERE node = OLD.id;
    RETURN NULL;
  END IF;
  r := public.b2_json(NEW.body); k := public.core_order_kind(r);
  tn := public.core_order_named(NEW.id, r);
  IF tn IS NOT NULL AND NEW."by" = public.core_operator() THEN ts := public.core_order_list(r); END IF;
  IF TG_OP = 'UPDATE' THEN
    o := public.b2_json(OLD.body); k0 := public.core_order_kind(o); tn0 := public.core_order_named(OLD.id, o);
    IF tn0 IS NOT NULL AND OLD."by" = public.core_operator() THEN ts0 := public.core_order_list(o); END IF;
  END IF;
  IF tn0 IS NOT NULL AND tn0 IS DISTINCT FROM tn THEN PERFORM public.core_order_drop(ARRAY[tn0]); ts0 := '{}'; END IF;
  IF tn IS NOT NULL AND ts IS DISTINCT FROM ts0 THEN
    PERFORM public.core_order_drop(ARRAY[tn]);
    IF cardinality(ts) > 0 THEN INSERT INTO public.sort_kind (kind, fields) VALUES (tn, ts); END IF;
  END IF;
  -- a new record has no key yet (a link or a filing needs the record first): its entries come with its first key
  IF TG_OP = 'INSERT' THEN RETURN NULL; END IF;
  -- a fill batch of either kind in flight finishes first, and the next one reads this body once it commits
  PERFORM pg_advisory_xact_lock_shared(20261211, h) FROM (SELECT DISTINCT hashtext(x) AS h FROM unnest(ARRAY[k, k0]) x WHERE x IS NOT NULL ORDER BY 1) y;
  DELETE FROM public.sort_key WHERE node = NEW.id;
  INSERT INTO public.sort_key SELECT * FROM public.core_sort_rows_of(NEW.id, NEW.seq, NEW.at, NEW.body, r, k, public.core_search_keys(NEW.id))
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION order_idx_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE s uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.src ELSE OLD.src END; d uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.dst ELSE OLD.dst END;
        n public.node; r jsonb; kd text;
BEGIN
  SELECT * INTO n FROM public.node WHERE id = d FOR SHARE;
  r := public.b2_json(n.body); kd := public.core_order_kind(r);
  -- a record of no kind has no entries
  IF kd IS NULL THEN RETURN NULL; END IF;
  PERFORM pg_advisory_xact_lock_shared(20261211, hashtext(kd));
  IF TG_OP = 'INSERT' THEN
    INSERT INTO public.sort_key SELECT * FROM public.core_sort_rows_of(d, n.seq, n.at, n.body, r, kd, ARRAY[s]) ON CONFLICT DO NOTHING;
  ELSIF NOT s = ANY (public.core_search_keys(d)) THEN
    DELETE FROM public.sort_key WHERE key = s AND node = d;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION order_idx_in_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_order_hold(ARRAY(SELECT DISTINCT a.node FROM added a WHERE a.kind = 5));
  INSERT INTO public.sort_key SELECT r.* FROM (SELECT DISTINCT a.anc, a.node FROM added a WHERE a.kind = 5) p,
         LATERAL public.core_sort_rows(p.node, ARRAY[p.anc]) r ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION order_idx_in_drop() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_order_hold(ARRAY(SELECT DISTINCT d.node FROM dropped d WHERE d.kind = 5));
  DELETE FROM public.sort_key s USING (SELECT DISTINCT d.anc, d.node FROM dropped d WHERE d.kind = 5) p
   WHERE s.key = p.anc AND s.node = p.node AND NOT p.anc = ANY (public.core_search_keys(p.node));
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_order_hold(ns uuid[]) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock_shared(20261211, h)
     FROM (SELECT DISTINCT hashtext(k.kd) AS h FROM (SELECT public.core_order_kind(public.b2_json(n.body)) AS kd FROM public.node n
                                                     WHERE n.id = ANY (ns) ORDER BY n.id FOR SHARE) k WHERE k.kd IS NOT NULL ORDER BY 1) x;
END$$;

CREATE OR REPLACE FUNCTION core_order_fill(k text, lim int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE fs text[]; pos uuid; fin boolean; ns uuid[]; i bigint;
BEGIN
  IF NOT public.core_fill_may(held => false) OR NOT public.core_lists_fill_on() THEN RETURN 0; END IF;   -- core_fill_may says no, or the lists' fill is stopped
  IF k IS NULL OR length(k) NOT BETWEEN 1 AND 94 OR coalesce(lim, 0) < 1 THEN RETURN 0; END IF;
  IF NOT public.core_heads_filled() THEN RETURN 0; END IF;           -- the kind's records are found by their heads: those come first
  IF NOT pg_try_advisory_xact_lock(20261211, hashtext(k)) THEN RETURN 0; END IF;
  fs := public.core_order_fields(k);
  IF cardinality(fs) = 0 THEN RETURN 0; END IF;
  SELECT f.upto, f.done INTO pos, fin FROM public.sort_kind f WHERE f.kind = k;
  IF fin THEN RETURN NULL; END IF;
  ns := ARRAY(SELECT h.node FROM public.node_head h WHERE h.kind = k AND (pos IS NULL OR h.node > pos) ORDER BY h.node LIMIT lim);
  INSERT INTO public.sort_key (key, node, field, kind, seq, e, v, is_text, x)
    SELECT y.id, o.* FROM (SELECT n.id, n.seq, n.body, public.b2_json(n.body) AS r FROM public.node n WHERE n.id = ANY (ns) OFFSET 0) t,
         LATERAL public.core_order_rows(t.id, t.seq, t.body, t.r, k, fs) o, unnest(public.core_search_keys(t.id)) y(id)
     WHERE public.core_order_kind(t.r) = k
    ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS i = ROW_COUNT;
  INSERT INTO public.sort_kind (kind, upto, done, fields) VALUES (k, coalesce(ns[cardinality(ns)], pos), coalesce(cardinality(ns), 0) < lim, fs)
    ON CONFLICT (kind) DO UPDATE SET upto = EXCLUDED.upto, done = EXCLUDED.done;
  IF coalesce(cardinality(ns), 0) < lim THEN RETURN NULL; END IF;
  RETURN i;
END$$;

CREATE OR REPLACE FUNCTION core_sort_key_fill(lim int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE pos uuid; ns uuid[]; i bigint;
BEGIN
  IF NOT public.core_fill_may(held => false) OR NOT public.core_lists_fill_on() THEN RETURN 0; END IF;   -- core_fill_may says no, or the lists' fill is stopped
  SELECT f.upto INTO pos FROM public.sort_key_fill f WHERE NOT f.done FOR UPDATE SKIP LOCKED;   -- one batch at a time
  IF NOT FOUND OR coalesce(lim, 0) < 1 THEN RETURN NULL; END IF;
  BEGIN
    ns := ARRAY(SELECT n.id FROM public.node n WHERE pos IS NULL OR n.id > pos ORDER BY n.id LIMIT lim FOR NO KEY UPDATE NOWAIT);
  EXCEPTION WHEN lock_not_available THEN RETURN 0;
  END;
  INSERT INTO public.sort_key SELECT r.* FROM unnest(ns) n(id), LATERAL public.core_sort_rows(n.id, public.core_search_keys(n.id)) r
   WHERE r.field = '' ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS i = ROW_COUNT;
  UPDATE public.sort_key_fill SET upto = coalesce(ns[cardinality(ns)], pos), done = coalesce(cardinality(ns), 0) < lim;
  IF coalesce(cardinality(ns), 0) < lim THEN RETURN NULL; END IF;
  RETURN i;
END$$;

-- In a database moved from before sort_key the step leaves sort_key_fill empty. Until the fill's first call no list takes sort_key for
-- complete; that call makes the row and starts every kind anew, since the kinds' marks were made for sort_entry.
CREATE OR REPLACE FUNCTION core_sort_key_begun() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.sort_key_fill) $$;
CREATE OR REPLACE FUNCTION core_sort_kind_done(k text) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_sort_key_begun() AND EXISTS (SELECT 1 FROM public.sort_kind d WHERE d.kind = k AND d.done) $$;
CREATE OR REPLACE FUNCTION core_sort_key_begin() RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_sort_key_begun() THEN RETURN; END IF;
  LOCK TABLE public.sort_key_fill IN EXCLUSIVE MODE;                -- two first calls make one row
  IF public.core_sort_key_begun() THEN RETURN; END IF;
  INSERT INTO public.sort_key_fill (upto, done) VALUES (NULL, false);
  UPDATE public.sort_kind SET upto = NULL, done = false;
END$$;

-- The lists' fill is not held by fills_on: until it ends, a list by a listed field of more records than a sort may take (find_sort_nodes)
-- is refused. lists_fill_on, true by default, is its own stop; whoever runs the database sets it.
CREATE OR REPLACE FUNCTION core_order_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); k text; r bigint; c bigint := 0;
BEGIN
  IF NOT public.core_fill_may(held => false) OR NOT public.core_lists_fill_on() THEN RETURN 0; END IF;   -- core_fill_may says no, or the lists' fill is stopped
  PERFORM public.core_sort_key_begin();
  LOOP
    IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
    r := public.core_sort_key_fill(500); c := c + coalesce(r, 0);
    EXIT WHEN r IS NULL OR r = 0;
  END LOOP;
  FOR k IN SELECT f.kind FROM public.sort_kind f WHERE NOT f.done ORDER BY f.kind LOOP
    LOOP
      IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
      r := public.core_order_fill(k, 500); c := c + coalesce(r, 0);
      EXIT WHEN r IS NULL OR r = 0;                       -- done, or a write of the kind is open: the next call goes on
    END LOOP;
  END LOOP;
  RETURN c;
END$$;

CREATE OR REPLACE FUNCTION core_order_idx_rebuilt() RETURNS TABLE (key uuid, node uuid, field text, kind text, seq bigint, e numeric, v text, is_text boolean, x numeric)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT y.id, o.* FROM (SELECT n.id, n.seq, n.at, n.body, public.b2_json(n.body) AS r FROM public.node n OFFSET 0) t,
         LATERAL (SELECT public.core_order_kind(t.r) AS kd) c,
         LATERAL (SELECT t.id, ''::text, c.kd, t.seq, extract(epoch FROM t.at), NULL::text, false, NULL::numeric
                   WHERE EXISTS (SELECT 1 FROM public.sort_key_fill f WHERE f.done)
                  UNION ALL
                  SELECT * FROM public.core_order_rows(t.id, t.seq, t.body, t.r, c.kd, public.core_order_fields(c.kd))
                   WHERE public.core_sort_kind_done(c.kd)) o,
         unnest(public.core_search_keys(t.id)) y(id)
   WHERE c.kd IS NOT NULL
$$;

CREATE OR REPLACE FUNCTION core_order_idx_diff() RETURNS TABLE (key uuid, node uuid, field text, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.key, o.key), coalesce(r.node, o.node), coalesce(r.field, o.field),
         CASE WHEN o.node IS NULL THEN 'missing' WHEN r.node IS NULL THEN 'too many' ELSE 'differs' END
    FROM public.core_order_idx_rebuilt() r
    FULL JOIN (SELECT i.* FROM public.sort_key i
                WHERE CASE WHEN i.field = '' THEN EXISTS (SELECT 1 FROM public.sort_key_fill f WHERE f.done)
                           ELSE public.core_sort_key_begun() AND NOT EXISTS (SELECT 1 FROM public.sort_kind f WHERE f.kind = i.kind AND NOT f.done) END) o
      ON o.key = r.key AND o.node = r.node AND o.field = r.field
   WHERE (o.key, o.node, o.kind, o.seq, o.e, o.v, o.is_text, o.x) IS DISTINCT FROM (r.key, r.node, r.kind, r.seq, r.e, r.v, r.is_text, r.x)
$$;

CREATE OR REPLACE FUNCTION core_order_idx_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_order_idx_diff() $$;

CREATE OR REPLACE FUNCTION core_order_idx_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(20261211, h) FROM (SELECT DISTINCT hashtext(f.kind) AS h FROM public.sort_kind f ORDER BY 1) x;
  CREATE TEMP TABLE core_order_idx_rb ON COMMIT DROP AS SELECT d.key, d.node, d.field FROM public.core_order_idx_diff() d;
  DELETE FROM public.sort_key o USING pg_temp.core_order_idx_rb d WHERE o.key = d.key AND o.node = d.node AND o.field = d.field;
  INSERT INTO public.sort_key (key, node, field, kind, seq, e, v, is_text, x)
    SELECT r.* FROM public.core_order_idx_rebuilt() r WHERE (r.key, r.node, r.field) IN (SELECT d.key, d.node, d.field FROM pg_temp.core_order_idx_rb d);
  SELECT count(*) INTO c FROM pg_temp.core_order_idx_rb;
  DROP TABLE pg_temp.core_order_idx_rb;
  RETURN c;
END$$;

CREATE OR REPLACE FUNCTION core_order_cands(ks uuid[], k text, f text, w jsonb, below bigint, up boolean, n int)
RETURNS TABLE (seq bigint, node uuid) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE i jsonb; o text; v jsonb; now_s numeric := extract(epoch FROM now()); t text; ls text; lp text; lx text; op text;
        tm text := ' AND o.v IS NOT NULL AND o.e IS NOT NULL AND coalesce(o.e, 0) ';   -- as sort_key_o has it
BEGIN
  -- each bound is a fixed fragment and each value a literal of its own type (format %s of a numeric, %L of a string): no text of the
  -- where becomes SQL; the plan sees the bounds and the sets, so the range is one index read and a set one read per value
  -- an entry whose node is gone (no key into node: a TRUNCATE or a replica-mode restore skips node_order_idx) is not a candidate
  t := format('SELECT o.seq, o.node FROM public.sort_key o WHERE o.key = kk.id AND o.kind = %L AND o.field = %L AND o.state = 0'
              ' AND EXISTS (SELECT 1 FROM public.node v WHERE v.id = o.node)', k, f);
  FOR i IN SELECT a FROM jsonb_array_elements(public.core_order_items(w)) a LOOP
    IF public.core_order_eq(i) = f THEN   -- a set: its strings by v, its numbers by x
      SELECT string_agg(DISTINCT format('%L', y #>> '{}'), ', ') FILTER (WHERE jsonb_typeof(y) = 'string'),
             string_agg(DISTINCT format('%L', left(y #>> '{}', 200)), ', ') FILTER (WHERE jsonb_typeof(y) = 'string'),
             string_agg(DISTINCT format('%s', y::numeric), ', ') FILTER (WHERE jsonb_typeof(y) = 'number') INTO ls, lp, lx
        FROM jsonb_array_elements(CASE WHEN i ? 'any' THEN i -> 'any' ELSE jsonb_build_array(i) END) e(x),
             jsonb_array_elements(CASE WHEN e.x ->> 'op' = 'in' THEN e.x -> 'value' ELSE jsonb_build_array(e.x -> 'value') END) y;
      t := t || ' AND (' || concat_ws(' OR ', CASE WHEN ls IS NOT NULL THEN 'o.is_text AND left(o.v, 200) IN (' || lp || ') AND o.v IN (' || ls || ')' END,
                                             CASE WHEN lx IS NOT NULL THEN 'o.x IN (' || lx || ')' END) || ')';
      CONTINUE;
    END IF;
    CONTINUE WHEN NOT public.core_order_bounds(i) OR i ? 'all' OR i ? 'any' OR i ->> 'path' <> 'record.' || f;
    o := i ->> 'op'; v := i -> 'value'; op := CASE o WHEN 'lt' THEN '<' WHEN 'le' THEN '<=' WHEN 'gt' THEN '>' ELSE '>=' END;
    t := t || CASE o
      WHEN 'past' THEN format(tm || '<= %s', now_s)
      WHEN 'future' THEN format(tm || '> %s', now_s)
      WHEN 'past_within' THEN format(tm || '<= %s' || tm || '>= %s', now_s, now_s - v::numeric)
      WHEN 'future_within' THEN format(tm || '> %s' || tm || '<= %s', now_s, now_s + v::numeric)
      ELSE CASE WHEN jsonb_typeof(v) = 'string'
                THEN format(' AND o.is_text AND left(o.v, 200) %s= %L AND o.v %s %L', left(op, 1), left(v #>> '{}', 200), op, v #>> '{}')
                ELSE format(' AND o.x %s %s', op, v::numeric) END END;
  END LOOP;
  t := t || CASE WHEN below IS NULL THEN '' WHEN up THEN format(' AND o.seq > %s', below) ELSE format(' AND o.seq < %s', below) END
       || CASE WHEN up THEN ' ORDER BY o.seq' ELSE ' ORDER BY o.seq DESC' END || format(' LIMIT %s', greatest(coalesce(n, 1), 1));
  t := 'SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest($1) kk(id), LATERAL (' || t || ') y'
       || CASE WHEN up THEN ' ORDER BY y.seq' ELSE ' ORDER BY y.seq DESC' END || format(' LIMIT %s', greatest(coalesce(n, 1), 1));
  RETURN QUERY EXECUTE t USING ks;
END$$;

CREATE OR REPLACE FUNCTION core_find_walk(ks uuid[], kind text, f text, ah boolean, ae numeric, av text, aseq bigint, up boolean, n int)
RETURNS TABLE (id uuid, seq bigint, h boolean, e numeric, v text) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE q text; dir text := CASE WHEN up THEN '' ELSE ' DESC' END; past text := CASE WHEN up THEN '>' ELSE '<' END;
BEGIN
  IF f IS NULL AND NOT EXISTS (SELECT 1 FROM public.sort_key_fill d WHERE d.done) THEN
    -- the place is in seconds, as the caller got it; the millisecond beside it lets the index find it
    q := 'SELECT h.node, h.seq, true, extract(epoch FROM h.at), NULL::text FROM public.node_head h WHERE h.kind = $1'
      || CASE WHEN ah IS NULL THEN '' ELSE format(' AND h.at %s= to_timestamp($4::float8) %s interval ''1 millisecond'' AND (extract(epoch FROM h.at), h.seq) %s ($4, $6)',
                                                  past, CASE WHEN up THEN '-' ELSE '+' END, past) END
      || replace(' ORDER BY h.at@, h.seq@ LIMIT $7', '@', dir);
    RETURN QUERY EXECUTE q USING kind, f, ah, ae, av, aseq, n;
    RETURN;
  END IF;
  -- the last write is the field '': no text, its time in e, so a place (true, e, '', seq) is (false, e, '', seq) there. The first
  -- comparison is the one the index can find; the second is the order itself, on the whole text
  IF f IS NULL THEN f := ''; ah := CASE WHEN ah IS NOT NULL THEN false END; av := NULL; END IF;
  q := 'SELECT o.node, o.seq, o.v IS NOT NULL AS h, o.e, o.v FROM public.sort_key o WHERE o.key = kk.id AND o.kind = $1 AND o.field = $2 AND o.state = 0'
    || CASE WHEN ah IS NULL THEN '' ELSE format(
         ' AND ((o.v IS NOT NULL), (o.e IS NOT NULL), coalesce(o.e, 0), coalesce(left(o.v, 200), '''')) %s= ($3, $4 IS NOT NULL, coalesce($4, 0), coalesce(left($5, 200), ''''))'
         ' AND ((o.v IS NOT NULL), (o.e IS NOT NULL), coalesce(o.e, 0), coalesce(o.v, ''''), o.seq) %s ($3, $4 IS NOT NULL, coalesce($4, 0), coalesce($5, ''''), $6)', past, past) END
    || replace(' ORDER BY (o.v IS NOT NULL)@, (o.e IS NOT NULL)@, coalesce(o.e, 0)@, coalesce(left(o.v, 200), '''')@, coalesce(o.v, '''')@, o.seq@ LIMIT $7', '@', dir);
  q := 'SELECT DISTINCT y.node, y.seq, y.h, y.e, y.v FROM unnest($8) kk(id), LATERAL (' || q || ') y';
  q := 'SELECT z.node, z.seq, ' || CASE WHEN f = '' THEN 'true, z.e, NULL::text' ELSE 'z.h, z.e, z.v' END || ' FROM (' || q || ') z'
    || replace(' ORDER BY z.h@, (z.e IS NOT NULL)@, coalesce(z.e, 0)@, coalesce(z.v, '''') COLLATE "C"@, z.seq@ LIMIT $7', '@', dir);
  RETURN QUERY EXECUTE q USING kind, f, ah, ae, av, aseq, n, ks;
END$$;

CREATE OR REPLACE FUNCTION core_find(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                          below bigint, up boolean, lim int, scan int)
RETURNS TABLE (id uuid, seq bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[]; rid uuid[] := '{}'; rs bigint[] := '{}';
        bx uuid[]; bs bigint[]; p int := 1; blk int; slow boolean := false;
        fk text[] := public.core_where_fact_kinds(cond); res text[];   -- the fact kinds the where reads (record.facts.<kind>)
        ofld text := CASE WHEN kind IS NOT NULL AND words IS NULL AND cond IS NOT NULL THEN public.core_order_field(kind, cond) END;
        fx text := public.core_where_needs_fact(cond);   -- a fact kind the where needs on every match, or NULL
        tm boolean := current_setting('core.timing', true) = 'on'; t0 timestamptz := clock_timestamp();   -- its steps timed
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(scan, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))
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
    ks := public.core_find_keys(me, ended);
  END IF;
  IF tm THEN PERFORM public.core_timing_add('core_find.keys', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  -- the candidates: per key the next `scan` entries past the cursor, read from the index in its own direction (two statements: an
  -- ORDER BY over a CASE would sort), one per node (DISTINCT ON seq), merged, the first `scan` in order
  IF ofld IS NOT NULL THEN   -- the where bounds a field the kind's Type lists: its index range is the candidates (reading/index-fields.sql)
    SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
      FROM public.core_order_cands(ks, kind, ofld, cond, below, up, scan) WITH ORDINALITY o(seq, node, i);
  ELSIF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq > below ORDER BY g.seq LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) ORDER BY q.seq LIMIT scan)   -- what waits for its words
        ) y
        ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq < below ORDER BY g.seq DESC LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) ORDER BY q.seq DESC LIMIT scan)   -- what waits for its words
        ) y
        ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF fx IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact_all f WHERE (f.body ->> 'kind') = fx LIMIT 4096) q) < 4096 THEN
    -- few facts of the kind the where needs (counted in fact_kind_node, at most 4096 read): the same candidates as the walk
    -- below, reached from those facts' nodes (search_idx_node) instead of every entry of t1 under each key: the same keys, term,
    -- cursor and other terms (each judged under its own key), one per seq, the first `scan` in order. Then the same filters
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM ((
        SELECT DISTINCT ON (s.seq) s.seq, s.node FROM (SELECT DISTINCT f.node FROM public.fact_all f WHERE (f.body ->> 'kind') = fx) fn
          JOIN public.search_idx s ON s.node = fn.node
         WHERE s.key = ANY (ks) AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = s.key AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan)
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq LIMIT scan)   -- what waits for its words
        ) y ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM ((
        SELECT DISTINCT ON (s.seq) s.seq, s.node FROM (SELECT DISTINCT f.node FROM public.fact_all f WHERE (f.body ->> 'kind') = fx) fn
          JOIN public.search_idx s ON s.node = fn.node
         WHERE s.key = ANY (ks) AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = s.key AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan)
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq DESC LIMIT scan)   -- what waits for its words
        ) y ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF up THEN
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq LIMIT scan)   -- what waits for its words
        ) y
      ORDER BY y.seq LIMIT scan) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq DESC LIMIT scan)   -- what waits for its words
        ) y
      ORDER BY y.seq DESC LIMIT scan) x;
  END IF;
  IF tm THEN PERFORM public.core_timing_add('core_find.cands', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  IF cn IS NULL THEN RETURN; END IF;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  -- the filters, from the front, a block of the candidates at a time (2 x lim, at least 32, doubling), until lim match (else,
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
         WHERE cond IS NULL OR public.core_when_rec(CASE WHEN cardinality(fk) > 0 THEN public.core_rec_facts(
                 CASE WHEN slow THEN public.b2_json(k.body) WHEN left(ltrim(k.body), 1) = '{' THEN k.body::jsonb END, k.x, fk, k.chg, res)
                 WHEN slow THEN public.b2_json(k.body) WHEN left(ltrim(k.body), 1) = '{' THEN k.body::jsonb END, k.body, cond, now())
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
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[];
        sx uuid[]; ss bigint[]; sh boolean[]; se numeric[]; sv text[]; cnt int; p int := 1; blk int; got int := 0; hit int[]; ord int[]; ox uuid[]; stp int; slow boolean := false;
        fk text[] := public.core_where_fact_kinds(cond); res text[];   -- the fact kinds the where reads (record.facts.<kind>)
        ofld text := CASE WHEN kind IS NOT NULL AND words IS NULL AND cond IS NOT NULL THEN public.core_order_field(kind, cond) END;
        walks boolean; turn int; judged bigint := 0; passed bigint := 0;
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(most, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))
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
    ks := public.core_find_keys(me, ended);
  END IF;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  walks := words IS NULL AND kind IS NOT NULL AND EXISTS (SELECT 1 FROM public.core_search_fill fl WHERE fl.done)
           AND CASE WHEN f IS NULL THEN public.core_heads_filled() AND (ah IS NULL OR (ah AND ae IS NOT NULL AND coalesce(av, '') = '' AND aseq IS NOT NULL))
                    ELSE (ah IS NULL OR aseq IS NOT NULL) AND f = ANY (public.core_order_fields(kind))
                         AND public.core_sort_kind_done(core_find_sorted.kind) END;
  -- 1 a short walk (20 x lim records), 2 the sort, 3 the long walk, when there is too much to sort. Each goes on where the one before ended.
  -- The short walk is left out for a caller who reaches no more than 500 records of the kind, and for a condition with a range of its own.
  turn := CASE WHEN walks AND ofld IS NULL AND (SELECT count(*) FROM (SELECT 1 FROM unnest(ks) kk(id) JOIN public.search_idx s ON s.key = kk.id
                                                                       WHERE s.term = t1 LIMIT 501) few) > 500 THEN 1 ELSE 2 END;
  LOOP
    WHILE turn <> 2 AND (turn = 3 OR passed < 20 * lim) LOOP
      IF judged >= most OR passed >= 20::bigint * most THEN
        RAISE EXCEPTION 'find: more than % candidates to sort', most USING ERRCODE = '54000';
      END IF;
      blk := least(greatest(2 * lim, 32) * (1 + passed / 1000), 5000);
      SELECT array_agg(w.x ORDER BY w.i), array_agg(w.s ORDER BY w.i), array_agg(w.h ORDER BY w.i), array_agg(w.e ORDER BY w.i), array_agg(w.v ORDER BY w.i)
        INTO sx, ss, sh, se, sv FROM public.core_find_walk(ks, kind, f, ah, ae, av, aseq, up, blk) WITH ORDINALITY w(x, s, h, e, v, i);
      cnt := coalesce(cardinality(sx), 0); passed := passed + cnt;
      EXIT WHEN cnt = 0;
      ah := sh[cnt]; ae := se[cnt]; av := sv[cnt]; aseq := ss[cnt];
      -- the caller's candidates, as the sort has them: with an entry of the kind's term under one of their keys, or queued under one
      ord := ARRAY(SELECT c.i FROM unnest(sx) WITH ORDINALITY c(x, i)
                    WHERE EXISTS (SELECT 1 FROM unnest(ks) kq(id) JOIN public.search_idx s ON s.key = kq.id AND s.term = t1 AND s.node = c.x WHERE s.seq IS NOT NULL)
                       OR EXISTS (SELECT 1 FROM public.search_pending sp
                                   WHERE sp.node = c.x AND sp.key = ANY (ks) AND public.core_kind_is(sp.node, core_find_sorted.kind)) ORDER BY c.i);
      IF cardinality(ord) > 0 THEN
        judged := judged + cardinality(ord);
        hit := public.core_find_judge(ARRAY(SELECT c.x FROM unnest(sx) WITH ORDINALITY c(x, i) WHERE c.i = ANY (ord) ORDER BY c.i),
                                      cond, inside, held, hk, ended, fk, res, lim - got);
        RETURN QUERY SELECT u.x, u.s, u.h, u.e, u.v FROM unnest(sx, ss, sh, se, sv) WITH ORDINALITY u(x, s, h, e, v, k)
                      WHERE u.k = ANY (ARRAY(SELECT ord[j] FROM unnest(hit) j)) ORDER BY u.k;
        got := got + cardinality(hit);
      END IF;
      EXIT WHEN got >= lim OR cnt < blk;
    END LOOP;
    IF got >= lim OR (turn <> 2 AND cnt < blk) THEN RETURN; END IF;    -- enough, or the end of the order
    turn := 2; ord := NULL;
    -- the candidates: per key every entry of the set, one per node (DISTINCT ON seq), at most most + 1 read; past most, refused
    IF ofld IS NOT NULL THEN   -- the where bounds a field the kind's Type lists: its range of the index is the candidates
      SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
        FROM public.core_order_cands(ks, kind, ofld, cond, NULL, true, most + 1) WITH ORDINALITY o(seq, node, i);
    ELSIF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the word index is being filled: the same candidates, read slower
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g LIMIT most + 1) y0
            UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q ORDER BY q.seq LIMIT most + 1)   -- and what is still queued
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
            UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q ORDER BY q.seq LIMIT most + 1)   -- and what is still queued
          ) y
        ORDER BY y.seq LIMIT most + 1) x;
    END IF;
    IF coalesce(cardinality(cn), 0) > most THEN
      IF turn = 2 AND walks THEN turn := 3; CONTINUE; END IF;
      RAISE EXCEPTION 'find: more than % candidates to sort', most USING ERRCODE = '54000';
    END IF;
    IF cn IS NULL THEN RETURN; END IF;
    EXIT;
  END LOOP;
  -- few of the set visible to the caller (fewer than 16 of 64 spread over it): the access check runs on the whole set first and only what the
  -- caller may see is read on; else it runs block by block below. The answer is the same: core_access judges each id on its own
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
  -- (2) from the front of the order: the keys are sorted once for the first block (a bounded sort, no record read again) and once
  -- whole if a later block is needed; ox has the ids in that order. Then the filters on a block at a time, twice the size each time,
  -- until lim match or none is left. No statement reads the candidate arrays by position per entry (each such read costs a copy of
  -- the array); they are matched by position instead.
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
    hit := ARRAY(SELECT j + p - 1 FROM unnest(public.core_find_judge(ox[p:p + blk - 1], cond, inside, held, hk, ended, fk, res, lim - got)) j);
    IF cardinality(hit) > 0 THEN
      RETURN QUERY SELECT u.x, u.s, u.h, u.e, u.v
                     FROM unnest(hit) WITH ORDINALITY j(n, o), unnest(ord) WITH ORDINALITY q(k, n),
                          unnest(sx, ss, sh, se, sv) WITH ORDINALITY u(x, s, h, e, v, k)
                    WHERE q.n = j.n AND u.k = q.k ORDER BY j.o;
    END IF;
    got := got + cardinality(hit); p := p + blk; blk := blk * 2;
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION prepared_difference(name text) RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN CASE prepared_difference.name
    WHEN 'closure' THEN public.core_closure_check()
    WHEN 'node_end' THEN public.core_node_end_check()
    WHEN 'node_head' THEN public.core_node_head_check()
    WHEN 'cgrant' THEN public.core_cgrant_check()
    WHEN 'search_idx' THEN public.core_search_check()
    WHEN 'sort_key' THEN public.core_order_idx_check()
    WHEN 'queue_open' THEN public.core_queue_open_check()
  END;
END$$;

CREATE OR REPLACE FUNCTION prepared_repair(name text) RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.core_prepared() p WHERE p.name = prepared_repair.name) THEN
    RAISE EXCEPTION 'no prepared table %', prepared_repair.name USING ERRCODE = '22023';
  END IF;
  RETURN CASE prepared_repair.name
    WHEN 'closure' THEN public.core_closure_repair()
    WHEN 'node_end' THEN public.core_node_end_repair()
    WHEN 'node_head' THEN public.core_node_head_repair()
    WHEN 'cgrant' THEN public.core_cgrant_repair()
    WHEN 'search_idx' THEN public.core_search_repair()
    WHEN 'sort_key' THEN public.core_order_idx_repair()
    WHEN 'queue_open' THEN public.core_queue_open_repair()
  END;
END$$;

CREATE OR REPLACE TRIGGER node_order_idx AFTER INSERT OR UPDATE OF body, at OR DELETE ON node FOR EACH ROW EXECUTE FUNCTION order_idx_node();
CREATE TRIGGER link_order_idx_i AFTER INSERT ON link FOR EACH ROW WHEN (NEW.kind IN (2, 3)) EXECUTE FUNCTION order_idx_link();
CREATE TRIGGER link_order_idx_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (2, 3)) EXECUTE FUNCTION order_idx_link();
CREATE TRIGGER closure_order_idx_i AFTER INSERT ON closure REFERENCING NEW TABLE AS added FOR EACH STATEMENT EXECUTE FUNCTION order_idx_in_add();
CREATE TRIGGER closure_order_idx_d AFTER DELETE ON closure REFERENCING OLD TABLE AS dropped FOR EACH STATEMENT EXECUTE FUNCTION order_idx_in_drop();

-- complete: false while rows are still being made for what was written before the table; a reader then takes the slower way.
CREATE OR REPLACE FUNCTION core_prepared() RETURNS TABLE (name text, says text, complete boolean) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'closure'::text AS name, 'who is in which group, and what is filed in what, at any depth'::text AS says, true AS complete
  UNION ALL SELECT 'node_end', 'which records are ended', true
  UNION ALL SELECT 'node_head', 'one short line for each record: its kind, size and time', public.core_heads_filled()
  UNION ALL SELECT 'cgrant', 'which collections a holder has a right to', true
  UNION ALL SELECT 'search_idx', 'which records hold a word', EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done)
  UNION ALL SELECT 'sort_key', 'the records under each key in the order of their last write and of the fields a kind is sorted and bounded by', NOT EXISTS (SELECT 1 FROM public.sort_kind f WHERE NOT f.done) AND EXISTS (SELECT 1 FROM public.sort_key_fill f WHERE f.done)
  UNION ALL SELECT 'queue_open', 'the work that is not finished', true
$$;
REVOKE ALL ON FUNCTION core_prepared() FROM PUBLIC;

CREATE OR REPLACE FUNCTION core_order_field(k text, w jsonb) RETURNS text LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT i.f FROM (SELECT coalesce(public.core_order_eq(a.v),
                                   CASE WHEN public.core_order_bounds(a.v) AND NOT (a.v ? 'all' OR a.v ? 'any') THEN substr(a.v ->> 'path', 8) END) AS f,
                          public.core_order_eq(a.v) IS NOT NULL AS eq, a.o
                     FROM jsonb_array_elements(public.core_order_items(w)) WITH ORDINALITY a(v, o)) i
   WHERE i.f <> 'facts' AND i.f = ANY (public.core_order_fields(k))
     AND public.core_sort_kind_done(k) ORDER BY i.eq DESC, i.o LIMIT 1
$$;

-- sort_entry is read by nothing from this step on; a record that goes still takes its entries with it, until the step that clears
-- old tables.
CREATE OR REPLACE FUNCTION sort_entry_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.sort_entry WHERE node = OLD.id;
  RETURN NULL;
END$$;
CREATE TRIGGER node_sort_entry_gone AFTER DELETE ON node FOR EACH ROW EXECUTE FUNCTION sort_entry_gone();
