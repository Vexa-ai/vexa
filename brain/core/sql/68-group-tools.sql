-- 68 (schema step 58): what a landed tool's `tv` means. A tool counts as the operator's when a member of the operator's group wrote
-- its current revision: the one rule core_declared (63, 64) and a node read's `vouched` already follow. core_landed_tools, the offer
-- for a caller who may not see the node it landed on (so for a landing on "all": everyone without a grant on that node), still read
-- step 16's hand-set mark (core_vouched), which nothing has set since: no tool it offered counted as the operator's.
-- As core_declared: under an automation's cause no writer is the operator. Which tools are offered is unchanged (61).
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_landed_tools() RETURNS TABLE (tid uuid, body text, rev int, sid uuid, landed_seq bigint, tv boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH ops AS MATERIALIZED (   -- core_declared's own: the operator's group's live members, or the operator alone while it has no person
    SELECT x.id FROM (SELECT public.core_operator_walk(NULL) AS id
                      UNION SELECT public.core_operator() WHERE NOT public.core_operator_remains(NULL)) x
     WHERE x.id IS NOT NULL AND public.core_is_operator_scope(nullif(current_setting('core.caller', true), '')::uuid))
  SELECT t.id, t.body, t.rev, s.id, min(g.seq), coalesce(t.by IN (SELECT ops.id FROM ops), false)
    FROM public.link g JOIN public.landed d ON d.scope = g.src AND d.setup = g.dst   -- the current version on that scope only
    JOIN public.node s ON s.id = g.dst JOIN public.link l ON l.dst = s.id AND l.kind = 5 JOIN public.node t ON t.id = l.src
   WHERE g.kind = 110 AND g.src = ANY (public.core_groups())   -- the caller, its groups and "all"; none once it has ended (C16)
     AND t.body LIKE '%"Tool"%'
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = s.id)
   GROUP BY t.id, t.body, t.rev, s.id, t.by
$$;
