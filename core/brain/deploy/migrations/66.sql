-- deploy/migrations/66.sql · step 65 -> 66 (core/sql/70-order-index.sql): find reads a set of values of a listed field from the order
-- index. A where item that limits a field its kind's Type lists in list_orders to a set of values (eq a string or a number, in such
-- values, or an any of those on the one field), in the top-level all or as the where itself (an any at the top, as a lookup of records
-- by name sends it), reads its candidates from that field's order_idx entries with those values (s, or x for numbers), through the
-- indexes step 64 made (order_idx_s, order_idx_x), instead of every record of the kind; only for a kind whose fill is done, as step 64's
-- ranges. Every filter after it runs as before (access, inside, held, ended, the whole where), so the answers are the same records.
-- New, internal (no grant): core_order_eq, core_order_items. Re-bodied, same signatures and grants: core_order_field (a set first,
-- else the first bound; an any at the top; a group does not bound), core_order_cands (the sets). core_find and core_find_sorted are
-- unchanged. nodata: nothing stored is written, no table, column or index is made, and no kind is filled (step 65's fill serves it).
-- The core names no kind and no field. Code of step 56 on runs on it unchanged.
-- Undo: the step-64 bodies of core_order_field and core_order_cands (core/sql/70-order-index.sql at step 65), then
-- DROP FUNCTION core_order_eq(jsonb), core_order_items(jsonb).
-- Corrected in place 13 Dec 2026 with step 64 (no database was past 63): core_order_cands reads past an order_idx entry whose node is gone.
-- from_sql: 7d34cbef68242211
-- compat_min: 56
SET ROLE core_owner;

-- the field one where item limits to a set of values (step 66), or NULL: an item eq with a string or a number, an item in with a non-empty
-- array of strings and numbers, or an any of such items all on the one field (an object with all or any is a group, as core_when_rec reads
-- it: an all is not one). A record matches such an item only when its field is a string or a number of the set, so the field's
-- order_idx entries with s or x in the set (core_order_cands) are a superset of the matches; core_when_rec still judges each.
CREATE FUNCTION public.core_order_eq(i jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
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
CREATE FUNCTION public.core_order_items(w jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN jsonb_typeof(w -> 'all') = 'array' THEN w -> 'all' WHEN jsonb_typeof(w) = 'object' AND NOT w ? 'all' AND w ? 'any' THEN jsonb_build_array(w)
              ELSE '[]'::jsonb END
$$;

-- the field of the where's items (core_order_items) that kind k's Type lists and one item limits to a set of values (core_order_eq), else
-- the first that one bounds; or NULL, also while kind k is not done (order_fill): then find reads its candidates as before. An item
-- bounds when its path is record.<field> and its op is past, future, past_within or future_within (with a number), or lt, le, gt or ge
-- with a string or a number; a group (all or any) does not bound. record.facts is never one (step 63 reads it from the facts).
-- Step 66: the sets, and an any at the top; before, only the top-level all's bounds.
CREATE OR REPLACE FUNCTION public.core_order_field(k text, w jsonb) RETURNS text LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT i.f FROM (SELECT coalesce(public.core_order_eq(a.v),
                                   CASE WHEN public.core_order_bounds(a.v) AND NOT (a.v ? 'all' OR a.v ? 'any') THEN substr(a.v ->> 'path', 8) END) AS f,
                          public.core_order_eq(a.v) IS NOT NULL AS eq, a.o
                     FROM jsonb_array_elements(public.core_order_items(w)) WITH ORDINALITY a(v, o)) i
   WHERE i.f <> 'facts' AND i.f = ANY (public.core_order_fields(k))
     AND EXISTS (SELECT 1 FROM public.order_fill d WHERE d.kind = k AND d.done) ORDER BY i.eq DESC, i.o LIMIT 1
$$;

-- the candidates of kind k whose field f is inside every bound and in every set the where's items (core_order_items) put on it: by seq
-- (up: ascending), past `below` when given, at most n. A superset of the records the where matches; core_when_rec still judges each.
CREATE OR REPLACE FUNCTION public.core_order_cands(k text, f text, w jsonb, below bigint, up boolean, n int)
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
REVOKE ALL ON FUNCTION public.core_order_eq(jsonb), public.core_order_items(jsonb) FROM PUBLIC;
