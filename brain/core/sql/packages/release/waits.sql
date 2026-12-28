-- What a release waits for when packages name each other, for packages/release/apply.sql.
SET ROLE core_owner;

-- ---- Packages that name each other
-- Releases go in as they are listed, and a link needs both its ends. The links and grants of a release whose other end only a later one makes:
-- [{"id", "key", "links", "grants"}]. They wait until every release of the request is written. ids, rels: every record of the request and its release.
CREATE FUNCTION core_release_waiting(recs public.core_release_record[], ids uuid[], rels int[]) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH at AS (SELECT e.id, min(e.rel) AS rel FROM unnest(ids, rels) e(id, rel) GROUP BY e.id),
  later AS MATERIALIZED (SELECT at.id::text AS id FROM at WHERE at.rel > (SELECT min(r.rel) FROM unnest(recs) r) AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = at.id))
  SELECT coalesce(jsonb_agg(jsonb_build_object('id', w.id, 'key', w.sent, 'links', w.ls, 'grants', w.gs) ORDER BY w.o), '[]') FROM (
    SELECT r.id, r.sent, r.o, (SELECT coalesce(jsonb_agg(l), '[]') FROM jsonb_array_elements(r.links) l WHERE l->>'dst' IN (SELECT id FROM later)) AS ls,
           (SELECT coalesce(jsonb_agg(g), '[]') FROM jsonb_array_elements(r.grants) g WHERE g->>'holder' IN (SELECT id FROM later)) AS gs
      FROM unnest(recs) r WHERE EXISTS (SELECT 1 FROM later)) w WHERE w.ls <> '[]' OR w.gs <> '[]' $$;

-- The records without what waits.
CREATE FUNCTION core_release_until_then(recs public.core_release_record[], waits jsonb) RETURNS public.core_release_record[] LANGUAGE plpgsql IMMUTABLE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE i int; w jsonb;
BEGIN
  IF waits = '[]' THEN RETURN recs; END IF;
  FOR i IN 1 .. cardinality(recs) LOOP
    SELECT x INTO w FROM jsonb_array_elements(waits) x WHERE x->>'id' = recs[i].id::text;
    CONTINUE WHEN NOT FOUND;
    recs[i].links := (SELECT coalesce(jsonb_agg(l ORDER BY o), '[]') FROM jsonb_array_elements(recs[i].links) WITH ORDINALITY x(l, o) WHERE NOT w->'links' @> jsonb_build_array(l));
    recs[i].grants := (SELECT coalesce(jsonb_agg(g ORDER BY o), '[]') FROM jsonb_array_elements(recs[i].grants) WITH ORDINALITY x(g, o) WHERE NOT w->'grants' @> jsonb_build_array(g));
  END LOOP;
  RETURN recs;
END$$;
