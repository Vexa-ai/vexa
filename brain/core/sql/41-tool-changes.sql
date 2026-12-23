-- core/sql/41-tool-changes.sql · schema step 30: core_tools_moved(lo, hi), whether a closed window of the stream could have changed
-- anyone's MCP tool list (27 Nov 2026, corefast.1). The change listener (core/api/listen.py) asks it once per tick that named changed
-- nodes, and only then does brain-api rebuild its shared tool lists (core/api/mcp.py). Before: every open GET /mcp stream rebuilt its
-- caller's list every 2 s (a LIKE scan over every node), ~1.5 tx/s per stream at ~100k rows each; 8 streams stalled /readyz.
-- What can change a tool list (mcp.DECLARED and core_landed_tools, 27-filing): a Tool, Setup or Collection node edited (or edited away
-- from one; a new node has no link yet, so it offers nothing), a membership (kind 1, the caller's groups), a landing (kind 110), an `in`
-- link (kind 5) from a Tool or Setup or from a node with one among its contents, and a see/change grant (kinds 2, 3) on a Tool or Setup or
-- on a node with one among its contents (a Setup's visibility moves MCP initialize's instructions) (core_may_see reaches through `in`, 05-access). Every one leaves a `core` fact (07-record) in the window.
-- Filing a leaf into a folder, or granting a folder with no Tool in it, changes no list and answers no (independent review 27 Nov).
-- "A Tool among its contents" is asked from the Tool side (the few Tool nodes by node_tool, 42-tool-index, then the closure key), so a
-- grant on a 50k-item folder costs what the tools cost, not 50k body tests. Clocks that write no fact (a link's until, a vouch, a
-- closure repair) are brain-api's (mcp.SSE_REFRESH_S).
-- The window is the stream's own [lo, hi) of top-level transaction ids (29-changes). Runs with no caller and answers one boolean: no
-- id, body or writer leaves it. Catalog only: no table, column, index or policy is touched.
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
