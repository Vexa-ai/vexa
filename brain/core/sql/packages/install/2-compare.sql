-- How does what came differ from what stands?
--
-- One comparison, for the first install, the next version, an earlier one and taking one out. It gives a step for each Package (its Setup, place 0) and for each Node
-- it brings or had: what becomes of its text, which links begin and which end. Whatever tells and whatever writes goes by these steps alone.
--
-- Whose a Node is, the Setup says itself: {"kind": "Setup", "name", "version", "uses", "rules", "source", "owns": {id: name}}.
--   owns   only an install changes it. A Node that a version drops ends and stays in the list, so it comes back in its place
SET ROLE core_owner;

CREATE FUNCTION core_compare(packs public.core_sent_package[], nodes public.core_sent_node[], at_group uuid) RETURNS SETOF public.core_install_step
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE were public.core_sent_node[] := ARRAY(SELECT n FROM public.core_sent_nodes(ARRAY(SELECT p FROM public.core_sent_before(packs, at_group) p), at_group) n);
BEGIN
  RETURN QUERY
  WITH p AS MATERIALIZED (SELECT x.*, public.core_setup_text(x, nodes) AS says FROM unnest(packs) x),
  owned AS MATERIALIZED (SELECT i.body->>'name' AS package, o.key::uuid AS id, o.value AS name FROM public.core_installed() i CROSS JOIN LATERAL jsonb_each_text(i.body->'owns') o WHERE i.at_group = core_compare.at_group),
  asked AS MATERIALIZED (
    SELECT p.name AS package, 0 AS place, p.setup AS id, 'setup:' || lower(p.name) AS name, 'Setup' AS kind, p.says AS body, NOT p.sent ? 'nodes' AS goes FROM p
    UNION ALL SELECT n.package, n.place, n.id, n.name, n.kind, n.body, false FROM unnest(nodes) n JOIN p ON p.name = n.package
    UNION ALL SELECT o.package, NULL, o.id, o.name, NULL, NULL, true FROM owned o JOIN p ON p.name = o.package       -- it had that one, and no longer brings it
     WHERE o.id NOT IN (SELECT n.id FROM unnest(nodes) n)),
  steps AS MATERIALIZED (
    SELECT a.*, v.id IS NOT NULL AS here, v.ended IS NOT NULL AS ended, v.kind AS was_kind, v.rev, public.core_json(v.body) AS before
      FROM asked a LEFT JOIN public.node v ON v.id = a.id),
  judged AS MATERIALIZED (
    SELECT s.*, coalesce(s.body, s.before) AS text,
           CASE WHEN NOT s.here THEN CASE WHEN s.goes THEN 'kept' ELSE 'new' END
                WHEN s.goes THEN CASE WHEN s.ended OR public.core_outlives(s.id, s.before) THEN 'kept' ELSE 'gone' END
                WHEN s.ended THEN 'back' END AS act FROM steps s),
  wanted AS MATERIALIZED (            -- `at`: the step it goes with
    SELECT l.* FROM public.core_links_said(nodes, core_compare.at_group) l
    UNION SELECT j.id, core_compare.at_group, j.id, 110 FROM judged j WHERE j.kind = 'Setup' AND j.act = 'new'),
  begins AS (SELECT w.at, jsonb_agg(jsonb_build_object('src', w.src, 'dst', w.dst, 'kind', w.kind) ORDER BY w.kind DESC, w.src, w.dst) AS links FROM wanted w
              WHERE NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = w.src AND l.dst = w.dst AND l.kind = w.kind AND (l.until IS NULL OR l.until > now())) GROUP BY w.at),
  -- what the version before said, and this one does not. What people linked or gave by hand stays. A Node that goes keeps its place, and its Group gives nothing any more
  ends AS (SELECT w.at, jsonb_agg(jsonb_build_object('src', w.src, 'dst', w.dst, 'kind', w.kind) ORDER BY w.kind, w.src, w.dst) AS links
             FROM public.core_links_said(were, core_compare.at_group) w JOIN public.link l ON l.src = w.src AND l.dst = w.dst AND l.kind = w.kind
            WHERE (public.core_means(w.kind::smallint) = 'right' OR w.at IN (SELECT n.id FROM unnest(nodes) n)) AND NOT EXISTS (SELECT 1 FROM wanted x WHERE x.src = w.src AND x.dst = w.dst AND x.kind = w.kind) GROUP BY w.at)
  SELECT j.package, j.place, j.id, j.name, coalesce(j.kind, j.was_kind), coalesce(j.act, CASE WHEN j.text = j.before THEN 'kept' ELSE 'changed' END), j.text, j.before, j.rev,
         coalesce(b.links, '[]'), coalesce(e.links, '[]')
    FROM judged j LEFT JOIN begins b ON b.at = j.id LEFT JOIN ends e ON e.at = j.id
    ORDER BY array_position(ARRAY(SELECT p.name FROM p ORDER BY p.place), j.package), j.place NULLS LAST, j.id;
END$$;

-- Whether a step writes the text of its Node: one that is new, changed or back. Of the others one stays as it is, and one ends.
CREATE FUNCTION core_gets_text(act text) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$ SELECT act IN ('new', 'changed', 'back') $$;

-- Every link and Right these Nodes say. One that is filed where each Group has its own lies in this Group's.
CREATE FUNCTION core_links_said(nodes public.core_sent_node[], at_group uuid) RETURNS TABLE (at uuid, src uuid, dst uuid, kind int) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.id, n.id, coalesce(CASE l->>'kind' WHEN '5' THEN public.core_own_collection_at((l->>'to')::uuid, $2) END, (l->>'to')::uuid), (l->>'kind')::int FROM unnest($1) n CROSS JOIN LATERAL jsonb_array_elements(n.links) l
  UNION SELECT n.id, (r->>'who')::uuid, n.id, (r->>'kind')::int FROM unnest($1) n CROSS JOIN LATERAL jsonb_array_elements(n.rights) r $$;

-- The text its Setup gets. A Node that another Package of the request brings passes to that one.
CREATE FUNCTION core_setup_text(pack public.core_sent_package, nodes public.core_sent_node[]) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH own AS (SELECT n.id::text AS id, n.name FROM unnest($2) n WHERE n.package = ($1).name),
       others AS (SELECT array_agg(n.id::text) AS ids FROM unnest($2) n WHERE n.package <> ($1).name)
  SELECT CASE WHEN ($1).sent ? 'nodes' THEN jsonb_strip_nulls(jsonb_build_object('kind', 'Setup', 'name', ($1).name, 'version', ($1).version, 'uses', ($1).uses,
                                                       'rules', ($1).sent->'rules', 'source', ($1).sent->'source')) ELSE ($1).before END
      || jsonb_build_object('owns', (coalesce(($1).before->'owns', '{}') - coalesce(others.ids, '{}')) || coalesce((SELECT jsonb_object_agg(own.id, own.name) FROM own), '{}'))
    FROM others $$;

-- An Automation that a version drops ends, but for one that has Nodes of its own, tied to it by its own Account: with it they would go. A note that
-- somebody else tied to it does not hold it.
CREATE FUNCTION core_outlives(node uuid, body jsonb) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT $2->>'kind' = 'Automation' AND EXISTS (SELECT 1 FROM public.link l WHERE l.dst = $1 AND l.kind = 6 AND l.by::text = $2->>'run_as') $$;
