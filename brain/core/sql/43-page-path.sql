-- core/sql/43-page-path.sql · schema step 31 (corefast.2, 27 Nov 2026): the page path costs its answer, not the caller's grants times
-- its rows. Load x100 on the stand (Postgres 17, 2 vCPU, 4 GB, 10 pooled backends; 100 owners of ~10k grants, a page every ~10 s,
-- no MCP): page p95 12.1 s, Postgres at 204% of 2 CPUs; pg_stat_statements top: the fact page of a node (the row policy fact_see judged
-- every scanned fact, core_may_change once per record fact) 152 s, core_may_see_any 136 s, core_last_facts 128 s, core_stream 127 s,
-- /v1/count 118 s (236 ms a call), the per-row access check 2.27 M calls 111 s, the durable guard's pg_settings read 15 s.
-- The class: one access answer worked out again and again inside one statement (per fact, per end, per window row), each time with
-- the caller's side (the caller, its groups, "all") looked up afresh. Here the caller's side is looked up once per statement and
-- each node gets both answers (see, change) from ONE probe of its grants; every rule stays exactly core_may_see's and core_may_change's
-- (05-access.sql) and fact_see's (08, 26, 31, 34). Catalog only: no table, column, index or policy changes; no stored row.
SET ROLE core_owner;

-- 1. core_access(ids): the ids among these the caller may see, each with whether it may also change it. One probe per id of the live
--    `see`/`change` links into the node or a collection it is in (closure kind 5), held by the caller's side: the highest kind found
--    (2 or 3) answers both: found = core_may_see, 3 = core_may_change (change includes see). The same two pins as core_may_see
--    (COALESCE(a.src, a.src), a.kind BETWEEN 2 AND 3). NULLs and repeats dropped; no caller: no rows. Internal: no grant to core_app
--    (core_may_see_any and core_may_change already answer the same to a caller, one way at a time).
CREATE FUNCTION core_access(ids uuid[]) RETURNS TABLE (id uuid, chg boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[];
BEGIN
  IF me IS NULL OR ids IS NULL OR public.core_caller_ended() THEN RETURN; END IF;   -- C16
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN QUERY
    SELECT t.x, t.k = 3 FROM (
      SELECT u.x, (SELECT max(a.kind) FROM public.link a
                    WHERE a.dst = ANY (ARRAY[u.x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = u.x AND c.kind = 5))
                      AND a.kind BETWEEN 2 AND 3
                      AND COALESCE(a.src, a.src) = ANY (g)
                      AND (a.until IS NULL OR a.until > now())) AS k
        FROM (SELECT DISTINCT v.x FROM unnest(ids) AS v(x) WHERE v.x IS NOT NULL) u OFFSET 0) t   -- OFFSET 0: one probe per id, not one per use of k
     WHERE t.k IS NOT NULL;
END$$;
REVOKE ALL ON FUNCTION core_access(uuid[]) FROM PUBLIC;

-- fact_see (08-walls, 26-provenance, 31-run-visible, 34-confirm) per fact, on a node the caller may see: a "change-only" fact needs
-- change on its node; any other needs sight. change-only: source 'confirm'; else (not a worker's `run`) source 'core', 'core:...',
-- 'consent' or a reserved source (core_reserved_source). The same test as core_last_facts (40) and core_stream (34).
CREATE FUNCTION core_fact_change_only(source text, body jsonb, res text[]) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT source = 'confirm' OR (NOT coalesce(source = 'worker' AND (body->>'kind') = 'run', false)
         AND (source = 'core' OR left(source, 5) = 'core:' OR source = 'consent' OR source = ANY (res)))
$$;
REVOKE ALL ON FUNCTION core_fact_change_only(text, jsonb, text[]) FROM PUBLIC;

-- 2. core_node_page(x, before, kinds, lim): the node read's head and its fact page in one call. Exactly what the read answered as
--    core_app: the node (id, body, rev, by, at) when the caller may see it (node_see = core_may_see), can_change = core_may_change, and
--    its facts newest first, below `before`, of `kinds` (body.kind; NULL = any), at most lim, those fact_see lets the caller read.
--    Before: fact_see judged every fact the page scanned (one core_may_change per record fact, the see wall per other fact): on a pin
--    read with fact_kinds every one of its facts was judged to find one. Now the node's two answers are worked out once and the facts
--    are read from fact_pkey (node, id) newest first with that one filter. No row when the caller may not see x.
CREATE FUNCTION core_node_page(x uuid, before bigint, kinds text[], lim int)
RETURNS TABLE (id uuid, body text, rev int, by uuid, at timestamptz, can_change boolean, facts json)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE c boolean; res text[];
BEGIN
  IF x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  SELECT a.chg INTO c FROM public.core_access(ARRAY[x]) a;
  IF NOT FOUND THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  -- step 69 (13 Dec 2026): with kinds, when the node has fewer than 256 facts of them (counted in the kind index, fact_kind_newest
  -- (node, kind, at, id), at most 256 entries read), those facts are read from that index and sorted by id: the same answer, however far
  -- back they are. Before, the kinds were only a filter on the walk of fact_pkey (node, id) newest first, so every newer fact of the
  -- node was read to find one (a kind with 30 facts, the oldest of a node's 150,000, the whole call: 4,327 buffers, 23 ms; now 39, 0.5 ms). With 256
  -- or more, and without kinds, the walk as before (a kind that common is met soon, newest first).
  IF kinds IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = x AND f.body->>'kind' = ANY (kinds)
                                                  ORDER BY f.node, f.body->>'kind', f.at, f.id LIMIT 256) k) < 256 THEN
    RETURN QUERY
      SELECT n.id, n.body, n.rev, n.by, n.at, c,
             (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                WITH k AS MATERIALIZED (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f WHERE f.node = x AND f.body->>'kind' = ANY (kinds))
                SELECT k.id, k.body, k.source, k.by, k.at FROM k
                 WHERE (before IS NULL OR k.id < before) AND (c OR NOT public.core_fact_change_only(k.source, k.body, res))
                 ORDER BY k.id DESC LIMIT lim) f)
        FROM public.node n WHERE n.id = x;
    RETURN;
  END IF;
  RETURN QUERY
    SELECT n.id, n.body, n.rev, n.by, n.at, c,
           (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
              SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
               WHERE f.node = x AND (before IS NULL OR f.id < before) AND (kinds IS NULL OR f.body->>'kind' = ANY (kinds))
                 AND (c OR NOT public.core_fact_change_only(f.source, f.body, res))
               ORDER BY f.id DESC LIMIT lim) f)
      FROM public.node n WHERE n.id = x;
END$$;
REVOKE ALL ON FUNCTION core_node_page(uuid, bigint, text[], int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_node_page(uuid, bigint, text[], int) TO core_app;

-- 3. core_node_ends(ids, cap, kinds, scan): the node read's ends (ends=1) and, with kinds, each end's last_fact, in one call with one
--    access answer per end. Exactly the rows of NODE_ENDS (the ends the caller may see; in id order, an end whose body would take the
--    running total of end bodies past cap comes with body NULL) and of core_last_facts for the ends with a body (the newest fact of one
--    of kinds among the end's `scan` newest facts fact_see shows the caller, or NULL). Before: the ends were judged three times
--    (core_may_see_any for the bodies, again for the last facts, then core_may_change once per end, each working out the caller's side).
CREATE FUNCTION core_node_ends(ids uuid[], cap bigint, kinds text[], scan int)
RETURNS TABLE (id uuid, body text, rev int, by uuid, at timestamptz, last_fact json, last_size int)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE res text[];
BEGIN
  IF ids IS NULL OR cap IS NULL THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ids) a),
    e AS MATERIALIZED (
      SELECT n.id, CASE WHEN sum(octet_length(n.body)) OVER (ORDER BY n.id) <= cap THEN n.body END AS body, n.rev, n.by, n.at, v.chg
        FROM v JOIN public.node n ON n.id = v.id)
    SELECT e.id, e.body, e.rev, e.by, e.at, lf.f, octet_length(lf.f::text)
      FROM e LEFT JOIN LATERAL (
        SELECT json_build_object('id', f.id, 'body', f.body, 'source', f.source, 'by', f.by, 'at', f.at) AS f
          FROM (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
                 WHERE f.node = e.id AND (e.chg OR NOT public.core_fact_change_only(f.source, f.body, res))
                 ORDER BY f.id DESC LIMIT scan) f
         WHERE kinds IS NOT NULL AND scan >= 1 AND e.body IS NOT NULL AND f.body->>'kind' = ANY (kinds)
         ORDER BY f.id DESC LIMIT 1) lf ON true
     ORDER BY e.id;
END$$;
REVOKE ALL ON FUNCTION core_node_ends(uuid[], bigint, text[], int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_node_ends(uuid[], bigint, text[], int) TO core_app;

-- 4. core_last_facts (40), same signature, same rows: the ends judged once each by core_access (both answers in one probe) instead of
--    core_may_see_any and then one core_may_change per end. Kept for code of step 29-30, which still calls it.
CREATE OR REPLACE FUNCTION core_last_facts(ids uuid[], kinds text[], scan int)
RETURNS TABLE (node uuid, id bigint, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        res text[];
BEGIN
  IF me IS NULL OR ids IS NULL OR kinds IS NULL OR scan IS NULL OR scan < 1 THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ids) a)
    SELECT v.id, lf.id, lf.body, lf.source, lf.by, lf.at
      FROM v CROSS JOIN LATERAL (
        SELECT f.id, f.body, f.source, f.by, f.at
          FROM (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
                 WHERE f.node = v.id AND (v.chg OR NOT public.core_fact_change_only(f.source, f.body, res))
                 ORDER BY f.id DESC LIMIT scan) f
         WHERE f.body->>'kind' = ANY (kinds)
         ORDER BY f.id DESC LIMIT 1) lf;
END$$;

-- 5. core_stream (34), same signature, same rows in the same order, now PL/pgSQL with a generic plan (a SQL function is planned again on
--    every call: ~1 ms of planning per stream read under load). The window [lo, hi) is read from fact_tx by its two keys (parameters of
--    the generic plan, so a range scan of the window, as core_stream_changes in 35), only (id, node, change-only) of each fact; then the window's
--    distinct nodes get one core_access call (the caller's side once, one probe per node), and only the page that passes is joined back
--    to fact for its bodies. Before: core_may_see / core_may_change once per fact of the window, each working out the caller's side.
CREATE OR REPLACE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE res text[];
BEGIN
  IF nullif(current_setting('core.caller', true), '') IS NULL OR lo IS NULL OR hi IS NULL THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH w AS MATERIALIZED (
      SELECT f.id, f.node, public.core_fact_change_only(f.source, f.body, res) AS co
        FROM public.fact f
       WHERE f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.id > coalesce(after, 0)
         AND (nodes IS NULL OR f.node = ANY (nodes))),
    v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ARRAY(SELECT DISTINCT w.node FROM w)) a),
    k AS MATERIALIZED (
      SELECT w.id, w.node FROM w JOIN v ON v.id = w.node WHERE v.chg OR NOT w.co
       ORDER BY w.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1))
    SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM k JOIN public.fact f ON f.node = k.node AND f.id = k.id
     ORDER BY f.id;
END$$;

-- 6. the durable guard (18), same refusals: synchronous_commit is read with current_setting (the value in force), and pg_settings (a
--    view over every setting, 2.5 ms a call under load: once per writing transaction) only when that value is weaker than "on", to
--    name its source. The value current_setting answers is pg_settings.setting.
CREATE OR REPLACE FUNCTION core_durable_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v text := current_setting('synchronous_commit'); src text;
BEGIN
  IF v NOT IN ('on', 'remote_apply') THEN
    SELECT setting, source INTO v, src FROM pg_settings WHERE name = 'synchronous_commit';
    IF v NOT IN ('on', 'remote_apply') AND src NOT IN ('default', 'configuration file', 'command line', 'environment variable') THEN
      RAISE EXCEPTION 'durable commits are required: synchronous_commit = % set by %', v, src USING ERRCODE = 'VX003';
    END IF;
  END IF;
  DELETE FROM public.durable_mark WHERE tx = NEW.tx;
  RETURN NULL;
END$$;

-- 7. core_declared(sh): the rows of mcp.DECLARED (27 Nov, u100 on the stand: the top statement, 195 of 313 s of statement time at 50
--    users, 0.96 s mean under load; its plan inlined the row policies of node and link four times over: ~15 ms and 1,200 buffers just to
--    plan, every tools/list and every stream open), as one function with no policy inlined: each Tool `in` a Setup or Collection (the
--    few Tools by node_tool, 42) is kept when its parent is landed (kind 110) on the caller's side (link pkey, one probe per side member)
--    or was written by the operator; only those rows are then judged, all in one core_access call. The same rows as DECLARED read as
--    core_app for every row brain-api keeps (landed_seq not null, or sv), each with the same columns:
--      a row: t, s and the link t -> s `in` all visible to the caller (node_see = core_may_see; an `in` link whose two ends the caller
--             sees is visible, link_see's both-sides case)
--      shared: s = sh, or an `in` link s -> sh visible to the caller (link_see for kind 5 with s seen: sh seen, or change on sh, or the
--              caller created s, core_creator)
--      tv, sv: t / s written by core_operator()
--      landed_seq: the lowest seq of a landing on s from the caller's side (the caller, its groups, "all") visible to the caller
--                  (link_see for kind 110: both ends seen)
CREATE FUNCTION core_declared(sh uuid)
RETURNS TABLE (tid uuid, body text, rev int, sid uuid, shared boolean, tv boolean, landed_seq bigint, sv boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; op uuid := public.core_operator();
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN; END IF;   -- C16
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN QUERY
    WITH c AS MATERIALIZED (
      SELECT t.id AS tid, t.by AS tby, s.id AS sid, s.by AS sby
        FROM public.node t JOIN public.link l ON l.src = t.id AND l.kind = 5 JOIN public.node s ON s.id = l.dst
       WHERE t.body LIKE '%"Tool"%' AND (s.body LIKE '%"Setup"%' OR s.body LIKE '%"Collection"%')),
    lg AS MATERIALIZED (
      SELECT x.src, x.dst, x.seq FROM unnest(g) AS m(id) JOIN public.link x ON x.src = m.id AND x.kind = 110
       WHERE x.dst IN (SELECT c.sid FROM c)),
    k AS MATERIALIZED (SELECT c.* FROM c WHERE c.sby = op OR c.sid IN (SELECT lg.dst FROM lg)),
    a AS MATERIALIZED (
      SELECT v.id, v.chg FROM public.core_access(ARRAY(SELECT k.tid FROM k UNION SELECT k.sid FROM k UNION SELECT lg.src FROM lg
                                                       UNION SELECT sh WHERE sh IS NOT NULL)) v)
    SELECT k.tid, t.body, t.rev, k.sid,
           (k.sid = sh OR EXISTS (SELECT 1 FROM public.link x WHERE x.src = k.sid AND x.kind = 5 AND x.dst = sh
                                    AND (sh IN (SELECT a.id FROM a)
                                         OR EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = k.sid AND cr.holder = me)))),
           (k.tby = op),
           (SELECT min(lg.seq) FROM lg WHERE lg.dst = k.sid AND lg.src IN (SELECT a.id FROM a)),
           (k.sby = op)
      FROM k JOIN public.node t ON t.id = k.tid
     WHERE k.tid IN (SELECT a.id FROM a) AND k.sid IN (SELECT a.id FROM a);
END$$;
REVOKE ALL ON FUNCTION core_declared(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_declared(uuid) TO core_app;

-- (core_node_page, core_node_ends and core_last_facts also run with enable_bitmapscan off: under a generic plan a node's newest facts
-- were read as a bitmap of ALL its facts and sorted, 6,700 buffers for an owner node of 10k record facts and facts_limit=1; the
-- backward scan of fact_pkey (node, id) reads the page only: 8 buffers.)
-- 8. a generic plan for the per-call functions of the node read (plan_cache_mode = force_generic_plan, as the functions above): PL/pgSQL
--    used a custom plan, so every call planned its statements again with the caller's side spelled out as a constant (core_access as
--    first written: 0.55 ms a call, 0.02 ms of it executing). Their plans are index probes whatever the values; the answers are unchanged.
ALTER FUNCTION core_may_see_any(uuid[]) SET plan_cache_mode = force_generic_plan;
ALTER FUNCTION core_node_links(uuid, int, text[], text, smallint, uuid, int) SET plan_cache_mode = force_generic_plan;
