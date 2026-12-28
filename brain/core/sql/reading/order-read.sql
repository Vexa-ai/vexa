-- The sort index read: which candidates of a kind a condition leaves, from sort_key (reading/index-fields.sql makes it). find.sql and
-- find-sorted.sql ask core_order_field which listed field a condition bounds, and core_order_cands for that field's range under each key.
SET ROLE core_owner;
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
-- bounds. NULL when there is none. A condition bounds a field when its path is record.<field> and
-- its test is past, future, past_within or future_within (with a number), or lt, le, gt or ge with a string or a number. A group does not
-- bound, and record.facts is never such a field.
CREATE FUNCTION core_order_field(k text, w jsonb) RETURNS text LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT i.f FROM (SELECT coalesce(public.core_order_eq(a.v),
                                   CASE WHEN public.core_order_bounds(a.v) AND NOT (a.v ? 'all' OR a.v ? 'any') THEN substr(a.v ->> 'path', 8) END) AS f,
                          public.core_order_eq(a.v) IS NOT NULL AS eq, a.o
                     FROM jsonb_array_elements(public.core_order_items(w)) WITH ORDINALITY a(v, o)) i
   WHERE i.f <> 'facts' AND i.f = ANY (public.core_order_fields(k)) ORDER BY i.eq DESC, i.o LIMIT 1
$$;

-- the candidates of kind k under the keys ks whose field f is inside every bound and in every set the where's items (core_order_items) put
-- on it: by seq (up: ascending), past `below` when given, at most n. Each key's range is read on its own and the ranges are merged, as
-- core_find merges its keys. A superset of the records the where matches under those keys; core_when_rec still judges each.
CREATE FUNCTION core_order_cands(ks uuid[], k text, f text, w jsonb, below bigint, up boolean, n int)
RETURNS TABLE (seq bigint, node uuid) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE i jsonb; o text; v jsonb; now_s numeric := extract(epoch FROM now()); t text; ls text; lp text; lx text; op text;
        tm text := ' AND o.v IS NOT NULL AND o.e IS NOT NULL AND coalesce(o.e, 0) ';   -- as sort_key_o has it
BEGIN
  -- each bound is a fixed fragment and each value a literal of its own type (format %s of a numeric, %L of a string): no text of the
  -- where becomes SQL; the plan sees the bounds and the sets, so the range is one index read and a set one read per value
  -- each range is read from its index alone (every index of sort_key carries seq and node); a record that is gone is no answer,
  -- because core_find_judge reads every candidate's record
  t := format('SELECT o.seq, o.node FROM public.sort_key o WHERE o.key = kk.id AND o.kind = %L AND o.field = %L', k, f);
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
