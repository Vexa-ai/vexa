-- deploy/migrations/30.sql · step 29 -> 30 (core/sql/41-tool-changes.sql): core_tools_moved(lo, hi), whether a closed stream window could have
-- changed anyone's MCP tool list; the change listener asks it so brain-api rebuilds its shared tool lists only then.
-- and (core/sql/42-tool-index.sql) partial indexes on node's Tool bodies (mcp.DECLARED starts from the tools) and Setup bodies by seq (MCP initialize's SETUPS).
-- Writes NO stored row: one function and two indexes added; no table, column or policy is touched. The index build holds node's
-- SHARE lock (writes wait, seconds at 50k nodes). Code of step 19 runs on it unchanged (brain-api rebuilds on every changed window when
-- the function is absent).
-- from_sql: 3a23cb4500b4e959
-- compat_min: 19
SET ROLE core_owner;

CREATE FUNCTION core_tools_moved(lo numeric, hi numeric) RETURNS boolean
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
        OR (((f.k = '5' AND f.side = 'src') OR (f.k IN ('2', '3') AND f.side = 'dst'))
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%'
                 OR EXISTS (SELECT 1 FROM (SELECT t.id FROM public.node t WHERE t.body LIKE '%"Tool"%'
                                           UNION ALL SELECT t.id FROM public.node t WHERE t.body LIKE '%"Setup"%' OFFSET 0) t
                             WHERE EXISTS (SELECT 1 FROM public.closure c WHERE c.node = t.id AND c.kind = 5 AND c.anc = f.node)))))
$$;
REVOKE ALL ON FUNCTION core_tools_moved(numeric, numeric) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_tools_moved(numeric, numeric) TO core_app;


CREATE INDEX node_tool ON node (id) WHERE body LIKE '%"Tool"%';
-- MCP initialize's SETUPS (mcp.py) reads the caller's Setups in core seq order, LIMIT 20: this index hands them over in that order
-- (it was a LIKE over every node body plus core_may_see per row: 14 s a call on the 2-vCPU x100 stand)
CREATE INDEX node_setup ON node (seq) WHERE body LIKE '%"Setup"%';
