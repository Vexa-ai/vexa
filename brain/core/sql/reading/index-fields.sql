-- sort_entry: an index of the fields a kind's Type lists in list_orders. A find that bounds such a field reads only that range, and a list in
-- the order of such a field reads only its first records, not every record of the kind.
--   an entry    one per record and field, the records without the field too. v: the value as text; is_text: it was a string; x: a number;
--               e: the time it says, in seconds. Together they are the order core_find_sorted gives: present, a time, the time, the text, seq
--   the Type    the node at the operator's key type:<kind>. It counts only while an operator wrote its current revision
--   sort_kind  one entry a kind. Absent: its Type lists no field. done: every record of the kind has its entries; until then the kind is
--               read the old way, with the same answers
-- The write path keeps the entries of a kind that has a sort_kind entry. When the Type's list changes, the kind's entries go and its
-- sort_kind entry starts anew; core_search_drain, which runs all the time, fills it. A write takes a shared lock on its kind, a fill or a
-- drop an exclusive one.
SET ROLE core_owner;

CREATE TABLE sort_entry (
  node  uuid NOT NULL,                     -- no key into node (as node_end): node_order_idx drops a record's entries when it goes
  field text NOT NULL,
  kind  text NOT NULL,
  seq   bigint NOT NULL,
  e     numeric,
  v     text COLLATE "C",
  is_text boolean NOT NULL,
  x     numeric,
  PRIMARY KEY (node, field)
);
-- left(v, 200): an index entry has a size limit, a value has none; whoever reads by it compares the whole value too
CREATE INDEX sort_entry_o ON sort_entry (kind, field, (v IS NOT NULL), (e IS NOT NULL), coalesce(e, 0), coalesce(left(v, 200), ''), seq);
CREATE INDEX sort_entry_t ON sort_entry (kind, field, left(v, 200)) INCLUDE (seq, node) WHERE is_text;
CREATE INDEX sort_entry_x ON sort_entry (kind, field, x) INCLUDE (seq, node) WHERE x IS NOT NULL;
ALTER TABLE sort_entry ENABLE ROW LEVEL SECURITY;
 ALTER TABLE sort_entry FORCE ROW LEVEL SECURITY;   -- owner only, like search_idx
CREATE TABLE sort_kind (
  kind   text PRIMARY KEY,
  upto   uuid,
  done   boolean NOT NULL DEFAULT false,
  fields text[] NOT NULL            -- what its Type lists, kept here so that a write of the kind need not read the Type
);
ALTER TABLE sort_kind ENABLE ROW LEVEL SECURITY;
 ALTER TABLE sort_kind FORCE ROW LEVEL SECURITY;

-- ---- The fields of a kind
-- The name of the Type that r (a parsed body) is, when node n is at the operator's key type:<name>, whoever wrote it; else NULL.
CREATE FUNCTION core_order_named(n uuid, r jsonb) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT r ->> 'name' WHERE r ->> 'kind' = 'Type' AND jsonb_typeof(r -> 'name') = 'string' AND length(r ->> 'name') BETWEEN 1 AND 94
     AND public.core_operator() IS NOT NULL AND n = public.core_key_id_of(public.core_operator(), 'type:' || (r ->> 'name'))
$$;

-- The same, but only when the first operator itself wrote the node's current revision; else NULL.
CREATE FUNCTION core_order_type(n uuid, r jsonb) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_order_named(n, r) WHERE EXISTS (SELECT 1 FROM public.node x WHERE x.id = n AND x.by = public.core_operator())
$$;

-- the field names a parsed Type body lists in list_orders, sorted, once each ('{}' when none)
CREATE FUNCTION core_order_list(r jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(SELECT DISTINCT f.v ->> 0 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(r -> 'list_orders') = 'array' THEN r -> 'list_orders'
                                                                       ELSE '[]'::jsonb END) f(v)
                WHERE jsonb_typeof(f.v) = 'string' AND (f.v ->> 0) ~ '^[A-Za-z_][A-Za-z0-9_]{0,63}$' ORDER BY 1)
$$;

-- the fields the Type at the operator's key type:<k> lists in list_orders, while the operator wrote its current revision ('{}'
-- when none, or when another wrote it: core_order_type)
CREATE FUNCTION core_order_fields(k text) RETURNS text[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT public.core_order_list(t.r) FROM (SELECT n.id, public.b2_json(n.body) AS r FROM public.node n
                     WHERE k IS NOT NULL AND length(k) BETWEEN 1 AND 94 AND public.core_operator() IS NOT NULL
                       AND n.id = public.core_key_id_of(public.core_operator(), 'type:' || k)) t
                    WHERE public.core_order_type(t.id, t.r) = k), '{}'::text[])
$$;

-- the kind a body is indexed under, as core_find_terms names it ('#kind:<kind>'), or NULL
CREATE FUNCTION core_order_kind(r jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE WHEN jsonb_typeof(r -> 'kind') = 'string' AND length(r ->> 'kind') BETWEEN 1 AND 94 THEN r ->> 'kind' END
$$;

-- ---- Writing the entries
-- the entries of one record: r its parsed body (b2_json), b its text, fs the fields
CREATE FUNCTION core_order_rows(n uuid, q bigint, b text, r jsonb, k text, fs text[])
RETURNS TABLE (node uuid, field text, kind text, seq bigint, e numeric, v text, is_text boolean, x numeric) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_variable
BEGIN
  RETURN QUERY SELECT n, f, k, q,
         CASE jsonb_typeof(r -> f)
           WHEN 'string' THEN CASE WHEN (r ->> f) ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$'
                                    AND substr(r ->> f, 18, 2) <> '60' AND pg_input_is_valid(r ->> f, 'timestamptz')
                               THEN extract(epoch FROM (r ->> f)::timestamptz) END      -- core_when_rec's own reading: keep the two the same
           WHEN 'number' THEN public.core_epoch(b::json #> ARRAY[f]) END,
         r ->> f, coalesce(jsonb_typeof(r -> f) = 'string', false),
         CASE WHEN jsonb_typeof(r -> f) = 'number' THEN (r -> f)::numeric END
    FROM unnest(fs) f;
END$$;

-- The entries of these kinds and their sort_kind entries go: the kinds are read the old way until a fill covers them again. Rows changed.
CREATE FUNCTION core_order_drop(ks text[]) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d bigint; f bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(20261211, h) FROM (SELECT DISTINCT hashtext(k) AS h FROM unnest(ks) k ORDER BY 1) x;
  DELETE FROM public.sort_entry WHERE kind = ANY (ks); GET DIAGNOSTICS d = ROW_COUNT;
  DELETE FROM public.sort_kind WHERE kind = ANY (ks); GET DIAGNOSTICS f = ROW_COUNT;
  RETURN d + f;
END$$;

-- A record's entries are made again when its body is written, for a kind with a sort_kind entry; a deleted record's go. A write of a node
-- at a type:<name> key that changes the list which counts drops that kind's index, and a fill starts anew when there is a list: written by
-- somebody other than the operator, or deleted, no list counts.
CREATE FUNCTION order_idx_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r jsonb; k text; o jsonb; k0 text; tn text; tn0 text; fs text[]; ts text[] := '{}'; ts0 text[] := '{}';
BEGIN
  -- a deleted record's entries go with it (the key into node did this; such a key alters node's own catalog entry, which
  -- the nodata check refuses); a fill batch of its kind in flight finishes first, so the delete sees that batch's entries
  IF TG_OP = 'DELETE' THEN
    o := public.b2_json(OLD.body); k0 := public.core_order_kind(o); tn0 := public.core_order_named(OLD.id, o);
    IF tn0 IS NOT NULL THEN PERFORM public.core_order_drop(ARRAY[tn0]); END IF;
    PERFORM pg_advisory_xact_lock_shared(20261211, hashtext(k0)) WHERE k0 IS NOT NULL;
    DELETE FROM public.sort_entry WHERE node = OLD.id;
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
  -- a fill batch of either kind in flight finishes first, and the next one reads this body once it commits
  PERFORM pg_advisory_xact_lock_shared(20261211, h) FROM (SELECT DISTINCT hashtext(x) AS h FROM unnest(ARRAY[k, k0]) x WHERE x IS NOT NULL ORDER BY 1) y;
  IF TG_OP = 'UPDATE' THEN DELETE FROM public.sort_entry WHERE node = NEW.id; END IF;
  SELECT f.fields INTO fs FROM public.sort_kind f WHERE f.kind = k;
  IF FOUND THEN
    INSERT INTO public.sort_entry (node, field, kind, seq, e, v, is_text, x) SELECT * FROM public.core_order_rows(NEW.id, NEW.seq, NEW.body, r, k, fs)
      ON CONFLICT DO NOTHING;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER node_order_idx AFTER INSERT OR UPDATE OF body OR DELETE ON node FOR EACH ROW EXECUTE FUNCTION order_idx_node();

-- The fill of kind k: the entries of its next lim records by id, found by their heads. While the kind has its sort_kind entry, writes keep
-- the kind's entries; `done` once a batch reads fewer than lim records. Returns the entries it wrote, 0 when a write of the kind has its lock
-- (call again later) or the Type lists no field, NULL once done. A batch commits with its place, and doing one again writes nothing twice.
CREATE FUNCTION core_order_fill(k text, lim int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE fs text[]; pos uuid; fin boolean; ns uuid[]; i bigint;
BEGIN
  IF k IS NULL OR length(k) NOT BETWEEN 1 AND 94 OR coalesce(lim, 0) < 1 THEN RETURN 0; END IF;
  IF NOT public.core_heads_filled() THEN RETURN 0; END IF;           -- the kind's records are found by their heads: those come first
  IF NOT pg_try_advisory_xact_lock(20261211, hashtext(k)) THEN RETURN 0; END IF;
  fs := public.core_order_fields(k);
  IF cardinality(fs) = 0 THEN RETURN 0; END IF;
  SELECT f.upto, f.done INTO pos, fin FROM public.sort_kind f WHERE f.kind = k;
  IF fin THEN RETURN NULL; END IF;
  ns := ARRAY(SELECT h.node FROM public.node_head h WHERE h.kind = k AND (pos IS NULL OR h.node > pos) ORDER BY h.node LIMIT lim);
  INSERT INTO public.sort_entry (node, field, kind, seq, e, v, is_text, x)
    SELECT o.* FROM (SELECT n.id, n.seq, n.body, public.b2_json(n.body) AS r FROM public.node n WHERE n.id = ANY (ns) OFFSET 0) t,
         LATERAL public.core_order_rows(t.id, t.seq, t.body, t.r, k, fs) o
     WHERE public.core_order_kind(t.r) = k
    ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS i = ROW_COUNT;
  INSERT INTO public.sort_kind (kind, upto, done, fields) VALUES (k, coalesce(ns[cardinality(ns)], pos), coalesce(cardinality(ns), 0) < lim, fs)
    ON CONFLICT (kind) DO UPDATE SET upto = EXCLUDED.upto, done = EXCLUDED.done;
  IF coalesce(cardinality(ns), 0) < lim THEN RETURN NULL; END IF;
  RETURN i;
END$$;

-- Goes on with the kinds that are not filled, a batch at a time, for about ms milliseconds. Returns the entries it wrote.
CREATE FUNCTION core_order_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); k text; r bigint; c bigint := 0;
BEGIN
  FOR k IN SELECT f.kind FROM public.sort_kind f WHERE NOT f.done ORDER BY f.kind LOOP
    LOOP
      IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
      r := public.core_order_fill(k, 500); c := c + coalesce(r, 0);
      EXIT WHEN r IS NULL OR r = 0;                       -- done, or a write of the kind is open: the next call goes on
    END LOOP;
  END LOOP;
  RETURN c;
END$$;

-- What the entries should be: every record of a kind that is filled. A kind still being filled is not judged.
CREATE FUNCTION core_order_idx_rebuilt() RETURNS TABLE (node uuid, field text, kind text, seq bigint, e numeric, v text, is_text boolean, x numeric) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT o.* FROM (SELECT f.kind AS k, public.core_order_fields(f.kind) AS fs FROM public.sort_kind f WHERE f.done) w
    JOIN public.node_head h ON h.kind = w.k JOIN public.node n ON n.id = h.node,
         LATERAL (SELECT public.b2_json(n.body) AS r) p, LATERAL public.core_order_rows(n.id, n.seq, n.body, p.r, w.k, w.fs) o
   WHERE public.core_order_kind(p.r) = w.k
$$;
CREATE FUNCTION core_order_idx_diff() RETURNS TABLE (node uuid, field text, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.node, o.node), coalesce(r.field, o.field), CASE WHEN o.node IS NULL THEN 'missing' WHEN r.node IS NULL THEN 'too many' ELSE 'differs' END
    FROM public.core_order_idx_rebuilt() r
    FULL JOIN (SELECT i.* FROM public.sort_entry i WHERE NOT EXISTS (SELECT 1 FROM public.sort_kind f WHERE f.kind = i.kind AND NOT f.done)) o
      ON o.node = r.node AND o.field = r.field
   WHERE (o.node, o.kind, o.seq, o.e, o.v, o.is_text, o.x) IS DISTINCT FROM (r.node, r.kind, r.seq, r.e, r.v, r.is_text, r.x)
$$;
CREATE FUNCTION core_order_idx_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_order_idx_diff() $$;
CREATE FUNCTION core_order_idx_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(20261211, h) FROM (SELECT DISTINCT hashtext(f.kind) AS h FROM public.sort_kind f ORDER BY 1) x;
  CREATE TEMP TABLE core_order_idx_rb ON COMMIT DROP AS SELECT d.node, d.field FROM public.core_order_idx_diff() d;
  DELETE FROM public.sort_entry o USING pg_temp.core_order_idx_rb d WHERE o.node = d.node AND o.field = d.field;
  INSERT INTO public.sort_entry (node, field, kind, seq, e, v, is_text, x)
    SELECT r.* FROM public.core_order_idx_rebuilt() r WHERE (r.node, r.field) IN (SELECT d.node, d.field FROM pg_temp.core_order_idx_rb d);
  SELECT count(*) INTO c FROM pg_temp.core_order_idx_rb;
  DROP TABLE pg_temp.core_order_idx_rb;
  RETURN c;
END$$;

-- ---- Reading them: which candidates a condition leaves
-- true when one where item bounds its field (core_order_field says how)
CREATE FUNCTION core_order_bounds(i jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT jsonb_typeof(i) = 'object' AND coalesce(i ->> 'path', '') ~ '^record[.][A-Za-z_][A-Za-z0-9_]{0,63}$'
     AND (i ->> 'op' IN ('past', 'future')
          OR (i ->> 'op' IN ('past_within', 'future_within') AND jsonb_typeof(i -> 'value') = 'number')
          OR (i ->> 'op' IN ('lt', 'le', 'gt', 'ge') AND jsonb_typeof(i -> 'value') IN ('string', 'number')))
$$;

-- The field that one condition limits to a set of values, or NULL: `eq` with a string or a number, `in` with a list of them, or an "any" of
-- such conditions all on one field. A record matches only when its field is one of the values, so the field's entries with those values
-- hold every match; core_when_rec still judges each.
CREATE FUNCTION core_order_eq(i jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN count(*) > 0 AND count(*) = count(l.f) AND count(DISTINCT l.f) = 1 THEN min(l.f) END
    FROM jsonb_array_elements(CASE WHEN jsonb_typeof(i) IS DISTINCT FROM 'object' OR i ? 'all' THEN '[]'::jsonb
                                   WHEN i ? 'any' THEN CASE WHEN jsonb_typeof(i -> 'any') = 'array' THEN i -> 'any' ELSE '[]'::jsonb END
                                   ELSE jsonb_build_array(i) END) a(v)
    LEFT JOIN LATERAL (
      SELECT substr(a.v ->> 'path', 8) AS f
       WHERE jsonb_typeof(a.v) = 'object' AND NOT (a.v ? 'all' OR a.v ? 'any')
         AND coalesce(a.v ->> 'path', '') ~ '^record[.][A-Za-z_][A-Za-z0-9_]{0,63}$'
         AND ((a.v ->> 'op' = 'eq' AND jsonb_typeof(a.v -> 'value') IN ('string', 'number'))
              OR (a.v ->> 'op' = 'in' AND jsonb_typeof(a.v -> 'value') = 'array' AND jsonb_array_length(a.v -> 'value') > 0
                  AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(a.v -> 'value') y WHERE jsonb_typeof(y) NOT IN ('string', 'number'))))) l ON true
$$;

-- the where's items find reads candidates by: its top-level all's, or the where itself as one item when it is an any (core_when_rec: all
-- first); '[]' else
CREATE FUNCTION core_order_items(w jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN jsonb_typeof(w -> 'all') = 'array' THEN w -> 'all' WHEN jsonb_typeof(w) = 'object' AND NOT w ? 'all' AND w ? 'any' THEN jsonb_build_array(w)
              ELSE '[]'::jsonb END
$$;

-- The field to read candidates by: one that kind k's Type lists and a condition limits to a set of values, else the first one a condition
-- bounds. NULL when there is none, or while the kind's index is not filled. A condition bounds a field when its path is record.<field> and
-- its test is past, future, past_within or future_within (with a number), or lt, le, gt or ge with a string or a number. A group does not
-- bound, and record.facts is never such a field.
CREATE FUNCTION core_order_field(k text, w jsonb) RETURNS text LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT i.f FROM (SELECT coalesce(public.core_order_eq(a.v),
                                   CASE WHEN public.core_order_bounds(a.v) AND NOT (a.v ? 'all' OR a.v ? 'any') THEN substr(a.v ->> 'path', 8) END) AS f,
                          public.core_order_eq(a.v) IS NOT NULL AS eq, a.o
                     FROM jsonb_array_elements(public.core_order_items(w)) WITH ORDINALITY a(v, o)) i
   WHERE i.f <> 'facts' AND i.f = ANY (public.core_order_fields(k))
     AND EXISTS (SELECT 1 FROM public.sort_kind d WHERE d.kind = k AND d.done) ORDER BY i.eq DESC, i.o LIMIT 1
$$;

-- the candidates of kind k whose field f is inside every bound and in every set the where's items (core_order_items) put on it: by seq
-- (up: ascending), past `below` when given, at most n. A superset of the records the where matches; core_when_rec still judges each.
CREATE FUNCTION core_order_cands(k text, f text, w jsonb, below bigint, up boolean, n int)
RETURNS TABLE (seq bigint, node uuid) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE i jsonb; o text; v jsonb; now_s numeric := extract(epoch FROM now()); t text; ls text; lp text; lx text; op text;
        tm text := ' AND o.v IS NOT NULL AND o.e IS NOT NULL AND coalesce(o.e, 0) ';   -- as sort_entry_o has it
BEGIN
  -- each bound is a fixed fragment and each value a literal of its own type (format %s of a numeric, %L of a string): no text of the
  -- where becomes SQL; the plan sees the bounds and the sets, so the range is one index read and a set one read per value
  -- an entry whose node is gone (no key into node: a TRUNCATE or a replica-mode restore skips node_order_idx) is not a candidate
  t := format('SELECT o.seq, o.node FROM public.sort_entry o WHERE o.kind = %L AND o.field = %L'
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
  RETURN QUERY EXECUTE t;
END$$;
