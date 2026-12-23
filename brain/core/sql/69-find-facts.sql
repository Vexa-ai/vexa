-- 69 (schema step 63): find reads a record's newest fact of a kind, and an inbox declaration may fold its items per a field.
-- 1. A find where (predicate.v1) may name record.facts.<kind>.<field>: the newest fact of that kind on the record (by fact id, the
--    newest write time, then id) that the caller may read (as fact_see and the node read judge it: a change-only fact needs change on the
--    node), read as its body with `at` set to the fact's own write time (UTC, RFC 3339), so record.facts.<kind>.at with past,
--    past_within, lt, gt, exists or missing says how long ago that kind was last written. Only the kinds a where names are read,
--    only for candidates the other filters have not already turned down, and each in one probe of fact_kind_newest (node, kind, at, id):
--    no scan of a record's facts. When a where names any record.facts path, record.facts in that where is this view (a body field
--    named facts is not read by it). A where without one is judged exactly as before.
-- 2. inbox:<name> may carry per: a record field path (record.<field>[.<field>], not record.facts): the items fold into one line per
--    distinct value of it, with a count and the newest item as the line (core/api/inbox.py). The value check is b2_decl_bad
--    (67-lease-guard.sql), so a declaration with a bad per is refused when it is landed.
-- Catalog and one index: nothing stored is written or changed.
SET ROLE core_owner;

CREATE INDEX fact_kind_newest ON public.fact (node, (body->>'kind'), at, id);
-- step 92: the nodes with facts of a kind, for a find whose where needs one (core_find)
CREATE INDEX fact_kind_node ON public.fact ((body->>'kind'), node);

-- the fact kinds a where reads through record.facts.<kind>[...], at any depth of all/any; '{}' when none (NULL where: none)
CREATE FUNCTION core_where_fact_kinds(w jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE
SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE t(x) AS (
    SELECT w WHERE jsonb_typeof(w) = 'object'
    UNION ALL
    SELECT e FROM t, jsonb_array_elements(CASE WHEN jsonb_typeof(coalesce(t.x -> 'all', t.x -> 'any')) = 'array'
                                               THEN coalesce(t.x -> 'all', t.x -> 'any') ELSE '[]'::jsonb END) e
     WHERE jsonb_typeof(e) = 'object')
  SELECT coalesce(array_agg(DISTINCT split_part(t.x ->> 'path', '.', 3)), '{}'::text[]) FROM t
   WHERE t.x ->> 'path' LIKE 'record.facts.%' AND split_part(t.x ->> 'path', '.', 3) <> ''
$$;
REVOKE ALL ON FUNCTION core_where_fact_kinds(jsonb) FROM PUBLIC;

-- r (a parsed record) with facts: {<kind>: <the newest fact of it n's reader may read, its body with at>} for each kind of fk; r as it is
-- when fk is empty or r is no JSON object. chg: the caller may change n (core_access); res: core_reserved_source (change-only facts)
CREATE FUNCTION core_rec_facts(r jsonb, n uuid, fk text[], chg boolean, res text[]) RETURNS jsonb LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN fk IS NULL OR cardinality(fk) = 0 OR r IS NULL OR jsonb_typeof(r) <> 'object' THEN r
    ELSE r || jsonb_build_object('facts', coalesce((
      SELECT jsonb_object_agg(k.k, f.b) FROM unnest(fk) k(k), LATERAL (
        SELECT CASE WHEN jsonb_typeof(ff.body) = 'object' THEN ff.body ELSE '{}'::jsonb END
               || jsonb_build_object('at', to_char(ff.at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')) AS b
          FROM public.fact ff
         WHERE ff.node = n AND (ff.body ->> 'kind') = k.k
           AND (coalesce(chg, false) OR NOT public.core_fact_change_only(ff.source, ff.body, coalesce(res, '{}'::text[])))
         ORDER BY ff.at DESC, ff.id DESC LIMIT 1) f), '{}'::jsonb)) END
$$;
REVOKE ALL ON FUNCTION core_rec_facts(jsonb, uuid, text[], boolean, text[]) FROM PUBLIC;
