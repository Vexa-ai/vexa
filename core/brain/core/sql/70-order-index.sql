-- 70 (schema step 64): an index of the fields a kind's Type lists in list_orders, so a find whose where bounds such a field reads only
-- the records in that range instead of every record of the kind. Expand, then fill (like step 36's search_idx seq): this step leaves
-- the index empty and writes nothing; a kind's index is read only once a fill has covered every record of it.
-- 1. order_idx has, for each record of a kind being filled or filled, each field its Type (the operator's key type:<kind>) lists in
--    list_orders, that field's value three ways, as a where reads it: e = its epoch as the time tests read it (past, future,
--    past_within, future_within: an RFC 3339 string with a zone, or an integer as written), s = a string as lt/le/gt/ge compare strings
--    (COLLATE "C"), x = a number as they compare numbers; with the record's seq. The fields are the Type's whatever its writer
--    (core_order_fields). Owner only (like search_idx): find reads it, no caller does.
--    Step 107: a Type counts only while its current revision was written by the operator (node.by = core_operator(), that one
--    identity): a revision anyone else wrote lists no field (core_order_type), and any write of it drops its kind.
-- 2. order_fill is the fill's place, one entry a kind: absent, the kind has no index; upto, the last node the fill passed (by id); done,
--    every record of the kind has its entries. core_order_fill(kind, lim) covers the next lim nodes by id; a kind is done when a batch
--    reads fewer than lim nodes. A kind's entries and its order_fill entry go together when its Type's list_orders (or name) changes (core_order_drop):
--    the kind is read the old way again until a fill covers it anew.
-- 3. Kept by the write path, for a kind with an order_fill entry: a record's entries are made again whenever its body is written (create,
--    edit, a revision restored, erase: node_order_idx), and go with the record (node_order_idx on its delete: no key into node, as
--    node_end, so step 64 leaves node's catalog as it was). A record write or delete takes a shared lock
--    on its kind (its old kind too) and a fill batch or a drop an exclusive one, so a record written during a fill is indexed by the body
--    it commits: the fill reads it after the write commits, or the write adds its entries after the batch commits.
-- 4. core_find and core_find_sorted (55-end.sql) take their candidates from it when a kind is named, no words are, the kind is done,
--    and the where's top level `all` bounds a listed field (core_order_field): the index range, by seq, past the cursor, at most scan
--    (sorted: most + 1), in place of every entry of the kind. Every filter after it runs as before (access, inside, held, ended, the
--    whole where), so the answer is the same records; only fewer candidates are read. A kind not done is read as before.
--    Step 66: an item that limits a listed field to a set of values (eq a string or a number, in such values, or an any of those on
--    the one field: core_order_eq), in the top-level `all` or as the where itself, is read the same way: the entries of those values (s
--    or x), by seq, through the same indexes, before any range. The kind's own fill serves it (step 65): no new entries, no new fill.
-- 5. The fill's caller: none yet. No caller ships with this step (no grant beyond the owner); every kind is read the old way until
--    a later change runs core_order_fill.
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

-- the name of the Type r (a parsed body) is, when node n is at the operator's key type:<name>, whoever wrote it; else NULL (step 107)
CREATE FUNCTION core_order_named(n uuid, r jsonb) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT r ->> 'name' WHERE r ->> 'kind' = 'Type' AND jsonb_typeof(r -> 'name') = 'string' AND length(r ->> 'name') BETWEEN 1 AND 94
     AND public.core_operator() IS NOT NULL AND n = public.core_key_id_of(public.core_operator(), 'type:' || (r ->> 'name'))
$$;

-- the name of the Type r (a parsed body) is, when node n is at the operator's key type:<name> and the operator wrote its current
-- revision (step 107: node.by = core_operator(), that one identity, not a member of its group); else NULL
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
-- (or name) changed drops its kind's index (core_order_drop), and its old name's when it left it; a record deleted drops its entries.
-- Step 107: any write of a node at a type:<name> key drops that kind, whatever it changed: a write by another turns them into its
-- writer, so its list counts no more (core_order_type) until the operator writes it again, and a fill then starts anew.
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
  tn := public.core_order_named(NEW.id, r);
  IF TG_OP = 'UPDATE' THEN o := public.b2_json(OLD.body); k0 := public.core_order_kind(o); tn0 := public.core_order_named(OLD.id, o); END IF;
  IF tn IS NOT NULL THEN PERFORM public.core_order_drop(ARRAY[tn]); END IF;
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
CREATE TRIGGER node_order_idx AFTER INSERT OR UPDATE OF body OR DELETE ON node FOR EACH ROW EXECUTE FUNCTION order_idx_node();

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

-- the field one where item limits to a set of values (step 66), or NULL: an item eq with a string or a number, an item in with a non-empty
-- array of strings and numbers, or an any of such items all on the one field (an object with all or any is a group, as core_when_rec reads
-- it: an all is not one). A record matches such an item only when its field is a string or a number of the set, so the field's
-- order_idx entries with s or x in the set (core_order_cands) are a superset of the matches; core_when_rec still judges each.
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

-- the field of the where's items (core_order_items) that kind k's Type lists and one item limits to a set of values (core_order_eq), else
-- the first that one bounds; or NULL, also while kind k is not done (order_fill): then find reads its candidates as before. An item
-- bounds when its path is record.<field> and its op is past, future, past_within or future_within (with a number), or lt, le, gt or ge
-- with a string or a number; a group (all or any) does not bound. record.facts is never one (step 63 reads it from the facts).
-- Step 66: the sets, and an any at the top; before, only the top-level all's bounds.
CREATE FUNCTION core_order_field(k text, w jsonb) RETURNS text LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT i.f FROM (SELECT coalesce(public.core_order_eq(a.v),
                                   CASE WHEN public.core_order_bounds(a.v) AND NOT (a.v ? 'all' OR a.v ? 'any') THEN substr(a.v ->> 'path', 8) END) AS f,
                          public.core_order_eq(a.v) IS NOT NULL AS eq, a.o
                     FROM jsonb_array_elements(public.core_order_items(w)) WITH ORDINALITY a(v, o)) i
   WHERE i.f <> 'facts' AND i.f = ANY (public.core_order_fields(k))
     AND EXISTS (SELECT 1 FROM public.order_fill d WHERE d.kind = k AND d.done) ORDER BY i.eq DESC, i.o LIMIT 1
$$;

-- the candidates of kind k whose field f is inside every bound and in every set the where's items (core_order_items) put on it: by seq
-- (up: ascending), past `below` when given, at most n. A superset of the records the where matches; core_when_rec still judges each.
CREATE FUNCTION core_order_cands(k text, f text, w jsonb, below bigint, up boolean, n int)
RETURNS TABLE (seq bigint, node uuid) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE i jsonb; o text; v jsonb; now_s numeric := extract(epoch FROM now()); t text; ls text; lx text;
BEGIN
  -- each bound is a fixed fragment and each value a literal of its own type (format %s of a numeric, %L of a string): no text of the
  -- where becomes SQL; the plan sees the bounds and the sets, so the range is one index read and a set one read per value
  -- an entry whose node is gone (no key into node: a TRUNCATE or a replica-mode restore skips node_order_idx) is not a candidate
  t := format('SELECT o.seq, o.node FROM public.order_idx o WHERE o.kind = %L AND o.field = %L'
              ' AND EXISTS (SELECT 1 FROM public.node v WHERE v.id = o.node)', k, f);
  FOR i IN SELECT a FROM jsonb_array_elements(public.core_order_items(w)) a LOOP
    IF public.core_order_eq(i) = f THEN   -- step 66: a set: its strings by s, its numbers by x
      SELECT string_agg(DISTINCT format('%L', y #>> '{}'), ', ') FILTER (WHERE jsonb_typeof(y) = 'string'),
             string_agg(DISTINCT format('%s', y::numeric), ', ') FILTER (WHERE jsonb_typeof(y) = 'number') INTO ls, lx
        FROM jsonb_array_elements(CASE WHEN i ? 'any' THEN i -> 'any' ELSE jsonb_build_array(i) END) e(x),
             jsonb_array_elements(CASE WHEN e.x ->> 'op' = 'in' THEN e.x -> 'value' ELSE jsonb_build_array(e.x -> 'value') END) y;
      t := t || ' AND (' || concat_ws(' OR ', CASE WHEN ls IS NOT NULL THEN 'o.s IN (' || ls || ')' END,
                                             CASE WHEN lx IS NOT NULL THEN 'o.x IN (' || lx || ')' END) || ')';
      CONTINUE;
    END IF;
    CONTINUE WHEN NOT public.core_order_bounds(i) OR i ? 'all' OR i ? 'any' OR i ->> 'path' <> 'record.' || f;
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
REVOKE ALL ON FUNCTION core_order_named(uuid, jsonb), core_order_type(uuid, jsonb), core_order_list(jsonb), core_order_fields(text), core_order_kind(jsonb), core_order_rows(uuid, bigint, text, jsonb, text, text[]),
  core_order_drop(text[]), core_order_fill(text, int), core_order_field(text, jsonb), core_order_bounds(jsonb), core_order_cands(text, text, jsonb, bigint, boolean, int),
  core_order_eq(jsonb), core_order_items(jsonb) FROM PUBLIC;
