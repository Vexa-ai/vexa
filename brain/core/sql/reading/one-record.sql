-- Records, one or many, in one call: each record the caller may see, its newest facts, a window of its links, its grants with a count of
-- the hidden ones, its end time; and the records at the other ends of its links. One record is a list of one.
-- It judges each record as the walls do (access/walls.sql), once for the caller's side; the links window is reading/links.sql's.
-- An edit's fact comes with the body before it (core_edit_body, records/earlier-texts.sql).
SET ROLE core_owner;

-- ---- Several nodes in one call
-- One answer for each id the caller may see: the node, its newest facts, a window of its links, its grants with a count of the hidden ones,
-- and its end time. No set order; an id that is not seen gives none; a repeated id gives one.
CREATE FUNCTION core_nodes_read(ids uuid[], before bigint, kinds text[], flim int, lk int, ek text[], la_dir text, la_kind smallint, la_id uuid,
                                llim int, lend boolean, gvia boolean, gend boolean, ga_dst uuid, ga_holder uuid, ga_kind smallint, glim int)
RETURNS TABLE (id uuid, body text, rev int, by uuid, at timestamptz, can_change boolean, facts json, links json, grants json, grants_hidden json, ended timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off SET enable_sort = off SET enable_incremental_sort = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; res text[];
BEGIN
  IF me IS NULL OR ids IS NULL OR flim IS NULL OR flim < 1 OR public.core_caller_ended() THEN RETURN; END IF;   -- as core_access
  g := public.core_side(me);
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ids) a)
    SELECT n.id, n.body, n.rev, n.by, n.at, v.chg,
           -- With kinds, when the node has fewer than 256 facts of them (counted in a kind index in no order, at most 256 entries
           -- read), those facts are read from that index and sorted by id; with 256 or more, or no kinds, fact_pkey (node, id) is
           -- walked newest first. The same answer either way.
           CASE WHEN kinds IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact_all f WHERE f.node = v.id AND f.body->>'kind' = ANY (kinds) LIMIT 256) k) < 256
           THEN (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                   WITH k AS MATERIALIZED (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact_all f WHERE f.node = v.id AND f.body->>'kind' = ANY (kinds))
                   SELECT k.id, public.core_edit_body(v.id, k.source, k.body, v.chg) AS body, k.source, k.by, k.at FROM k
                    WHERE (before IS NULL OR k.id < before) AND (v.chg OR NOT public.core_fact_change_only(k.source, k.body, res))
                    ORDER BY k.id DESC LIMIT flim) f)
           ELSE (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                   SELECT f.id, public.core_edit_body(v.id, f.source, f.body, v.chg) AS body, f.source, f.by, f.at FROM public.fact_all f
                    WHERE f.node = v.id AND (before IS NULL OR f.id < before) AND (kinds IS NULL OR f.body->>'kind' = ANY (kinds))
                      AND (v.chg OR NOT public.core_fact_change_only(f.source, f.body, res))
                    ORDER BY f.id DESC LIMIT flim) f) END,
           (SELECT coalesce(json_agg(json_strip_nulls(json_build_object('id', x.id, 'kind', x.kind, 'dir', x.dir, 'until', x.until,
                     'by', x.by, 'at', x.at, 'readable', x.readable,
                     'ended', CASE WHEN x.readable AND EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = x.id) THEN true END)) ORDER BY x.o), '[]')
              FROM public.core_link_win(v.id, v.chg, me, g, lk, ek, la_dir, la_kind, la_id, llim, lend)
                   WITH ORDINALITY AS x(id, kind, dir, until, by, at, readable, o)),
           gr.grants, gr.hidden,
           (SELECT e.at FROM public.node_end e WHERE e.node = v.id)
      FROM v JOIN public.node n ON n.id = v.id
      CROSS JOIN LATERAL public.core_grants_of(v.id, me, g, gvia, gend, ga_dst, ga_holder, ga_kind, glim) gr;
END$$;

-- The nodes at the other ends of listed links, for many nodes in one call: each (node, far node) pair of the two arrays, when the caller may
-- see the far node. Its body is NULL once that node's running total of far bodies, in id order, passes `cap`; its last fact comes only with a
-- body. Each far node is judged once, whichever nodes list it. Ordered by node, then far node.
CREATE FUNCTION core_nodes_far(nodes uuid[], far uuid[], cap bigint, kinds text[], scan int)
RETURNS TABLE (node uuid, id uuid, body text, rev int, by uuid, at timestamptz, last_fact json, last_size int)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE res text[];
BEGIN
  IF nodes IS NULL OR far IS NULL OR cap IS NULL THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH p AS MATERIALIZED (SELECT DISTINCT u.nd, u.e FROM unnest(nodes, far) AS u(nd, e) WHERE u.nd IS NOT NULL AND u.e IS NOT NULL),
    v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ARRAY(SELECT DISTINCT p.e FROM p)) a),
    e AS MATERIALIZED (
      SELECT p.nd, n.id, CASE WHEN sum(octet_length(n.body)) OVER (PARTITION BY p.nd ORDER BY n.id) <= cap THEN n.body END AS body,
             n.rev, n.by, n.at, v.chg
        FROM p JOIN v ON v.id = p.e JOIN public.node n ON n.id = v.id),
    l AS MATERIALIZED (
      SELECT k.id, lf.f FROM (SELECT DISTINCT e.id, e.chg FROM e WHERE e.body IS NOT NULL) k CROSS JOIN LATERAL (
        SELECT json_build_object('id', f.id, 'body', f.body, 'source', f.source, 'by', f.by, 'at', f.at) AS f
          FROM (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact_all f
                 WHERE f.node = k.id AND (k.chg OR NOT public.core_fact_change_only(f.source, f.body, res))
                 ORDER BY f.id DESC LIMIT scan) f
         WHERE kinds IS NOT NULL AND scan >= 1 AND f.body->>'kind' = ANY (kinds)
         ORDER BY f.id DESC LIMIT 1) lf)
    SELECT e.nd, e.id, e.body, e.rev, e.by, e.at, CASE WHEN e.body IS NOT NULL THEN l.f END,
           CASE WHEN e.body IS NOT NULL THEN octet_length(l.f::text) END
      FROM e LEFT JOIN l ON l.id = e.id
     ORDER BY e.nd, e.id;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_nodes_read(uuid[], bigint, text[], int, int, text[], text, smallint, uuid, int, boolean, boolean, boolean, uuid, uuid, smallint, int),
  core_nodes_far(uuid[], uuid[], bigint, text[], int)
 TO core_app;
