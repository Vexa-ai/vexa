-- core/sql/61-tool-removal.sql · schema step 51: a declared tool can be taken off the tool list (7 Dec 2026).
--
-- Before this step a Tool stayed offered after each of the three ways to take it off: ending the Tool or its Setup (an ended node is
-- read as before, 55-end.sql, and neither list read node_end), landing a newer version of the Setup without it (a landing link is
-- never taken back, 21-b2-*.sql; the lists counted every kind-110 link, not the version `landed` names as current), and, for a
-- Setup the operator wrote, nothing at all (the operator's path ignored landings). From here:
--   ended      a Tool, or the Setup or Collection it is `in`, with a node_end entry offers nothing (core_ended_at's table, read here as
--              core_owner: the lists are SECURITY DEFINER and judge visibility themselves, as before)
--   landed     a landing (kind 110, scope -> setup) offers its setup's tools only while `landed` names that setup as the current
--              version under its name on that scope
--   operator   a Setup or Collection the operator wrote is offered as before, unless a landing on the caller's side (the caller, its
--              groups, "all") names another setup under the same name at the same or a newer version, and the operator made that
--              landing or wrote that setup: that one supersedes it (a group creator's own same-name setup never does)
-- The tool counter (41-tool-*.sql) also answers yes for an end or an undo (node.end / node.unend) of a Tool, Setup or Collection, so a
-- live session's list is rebuilt and it hears notifications/tools/list_changed. A newer landing already counted (kind 110).
-- Function bodies only: same signatures, results and grants as 27, 41 and 43; nothing is stored (nodata).
SET ROLE core_owner;

-- core_declared (43-*.sql, item 7), with the three cases above
CREATE OR REPLACE FUNCTION core_declared(sh uuid)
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
       WHERE t.body LIKE '%"Tool"%' AND (s.body LIKE '%"Setup"%' OR s.body LIKE '%"Collection"%')
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)       -- ended: the Tool
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = s.id)),     -- ended: its Setup or Collection
    lg AS MATERIALIZED (
      SELECT x.src, x.dst, x.seq FROM unnest(g) AS m(id) JOIN public.link x ON x.src = m.id AND x.kind = 110
       WHERE x.dst IN (SELECT c.sid FROM c)
         AND EXISTS (SELECT 1 FROM public.landed d WHERE d.scope = x.src AND d.setup = x.dst)),   -- landed: the current version only
    k AS MATERIALIZED (
      SELECT c.* FROM c
       WHERE c.sid IN (SELECT lg.dst FROM lg)
          OR (c.sby = op AND NOT EXISTS (                                               -- operator: unless superseded on the caller's side
                SELECT 1 FROM public.node s JOIN public.landed d ON d.scope = ANY (g)
                 WHERE s.id = c.sid AND d.setup <> c.sid
                   AND d.name = public.b2_json(s.body)->>'name'
                   AND d.version >= CASE WHEN jsonb_typeof(public.b2_json(s.body)->'version') = 'number'
                                         THEN (public.b2_json(s.body)->>'version')::numeric ELSE 0 END
                   AND (d.by = op                                                       -- only the operator's own landing,
                        OR EXISTS (SELECT 1 FROM public.node s2 WHERE s2.id = d.setup AND s2.by = op))))),   -- or a Setup the operator wrote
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

-- core_landed_tools (27-filing.sql): the group offering, with the ended and landed cases
CREATE OR REPLACE FUNCTION core_landed_tools() RETURNS TABLE (tid uuid, body text, rev int, sid uuid, landed_seq bigint, tv boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT t.id, t.body, t.rev, s.id, min(g.seq), public.core_vouched_now(t.id)
    FROM public.link g JOIN public.landed d ON d.scope = g.src AND d.setup = g.dst   -- the current version on that scope only
    JOIN public.node s ON s.id = g.dst JOIN public.link l ON l.dst = s.id AND l.kind = 5 JOIN public.node t ON t.id = l.src
   WHERE g.kind = 110 AND g.src = ANY (public.core_groups())   -- the caller, its groups and "all"; none once it has ended (C16)
     AND t.body LIKE '%"Tool"%'
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = s.id)
   GROUP BY t.id, t.body, t.rev, s.id
$$;

-- the tool counter (41-tool-*.sql): also an end or an undo of a Tool, Setup or Collection (its node.end / node.unend fact)
CREATE OR REPLACE FUNCTION core_tools_moved(lo numeric, hi numeric) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH f AS MATERIALIZED (
    SELECT f.node, f.body->>'op' AS op, f.body->>'kind' AS k, f.body->>'side' AS side,
           CASE WHEN f.body->>'op' = 'node.edit' THEN f.body->>'prev' END AS prev
      FROM public.fact f
     WHERE lo IS NOT NULL AND hi IS NOT NULL AND f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.source = 'core')
  SELECT EXISTS (
    SELECT 1 FROM f LEFT JOIN public.node n ON n.id = f.node
     WHERE f.k IN ('1', '110')
        OR (f.op = 'node.edit'
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%' OR n.body LIKE '%"Collection"%'
                 OR f.prev LIKE '%"Tool"%' OR f.prev LIKE '%"Setup"%' OR f.prev LIKE '%"Collection"%'))
        OR (f.op IN ('node.end', 'node.unend')
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%' OR n.body LIKE '%"Collection"%'))
        OR (((f.k = '5' AND f.side = 'src') OR (f.k IN ('2', '3') AND f.side = 'dst'))
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%'
                 OR EXISTS (SELECT 1 FROM (SELECT t.id FROM public.node t WHERE t.body LIKE '%"Tool"%'
                                           UNION ALL SELECT t.id FROM public.node t WHERE t.body LIKE '%"Setup"%' OFFSET 0) t
                             WHERE EXISTS (SELECT 1 FROM public.closure c WHERE c.node = t.id AND c.kind = 5 AND c.anc = f.node)))))
$$;
