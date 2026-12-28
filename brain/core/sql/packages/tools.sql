-- The one list of tools a caller is offered, and whether an operator wrote them.
-- A tool is offered while its setup is landed on the caller's side (the caller, its groups, "all") as the current version under its name,
-- and neither the tool nor its setup has ended; nobody's setup is offered without a landing. A tool counts as the operator's when a member
-- of the operator's group wrote its current revision, never under an automation's cause. Only a tool the caller may see, in a setup it may
-- see, is offered. The list is read from the landings and the heads when a caller asks; the API keeps it until a window of changes could
-- have moved it (core_tools_moved_by).
SET ROLE core_owner;

-- Each tool the caller may see, of each setup it may see that is landed on its side: landed_seq is the earliest landing there, tv and sv
-- whether an operator wrote the tool's and the setup's current revisions. The tools are looked up in a hash of the Tool heads, so a record
-- that is no tool is not read, and both ends are judged in one core_access call.
CREATE FUNCTION core_tools_offered() RETURNS TABLE (tid uuid, body text, rev int, sid uuid, landed_seq bigint, tv boolean, sv boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH ops AS MATERIALIZED (   -- the operator's group's live members, or the operator alone while it has no person (core_operator_member);
    SELECT x.id FROM (SELECT public.core_operator_walk(NULL) AS id   -- under an automation's cause no writer is the operator
                      UNION SELECT public.core_operator() WHERE NOT public.core_operator_remains(NULL)) x
     WHERE x.id IS NOT NULL AND public.core_is_operator_scope(nullif(current_setting('core.caller', true), '')::uuid)),
  ls AS MATERIALIZED (   -- the setups in force on the caller's side, the current version on each scope only; none once it has ended
    SELECT g.dst AS sid, min(g.seq) AS seq FROM public.link g JOIN public.landed d ON d.scope = g.src AND d.setup = g.dst
     WHERE g.kind = 110 AND g.src = ANY (public.core_groups()) AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = g.dst)
     GROUP BY g.dst),
  k AS MATERIALIZED (   -- their live tools
    SELECT l.src AS tid, ls.sid, ls.seq FROM ls JOIN public.link l ON l.dst = ls.sid AND l.kind = 5
     WHERE (l.src IN (SELECT h.node FROM public.node_now h WHERE h.kind = 'Tool')) IS TRUE   -- IS TRUE: a hash of the tools, never a join
       AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src)),
  seen AS MATERIALIZED (SELECT v.id FROM public.core_access(ARRAY(SELECT k.tid FROM k UNION SELECT k.sid FROM k)) v)
  SELECT t.id, t.body, t.rev, k.sid, k.seq, coalesce(t.by IN (SELECT ops.id FROM ops), false), coalesce(s.by IN (SELECT ops.id FROM ops), false)
    FROM k JOIN public.node t ON t.id = k.tid JOIN public.node s ON s.id = k.sid
   WHERE k.tid IN (SELECT seen.id FROM seen) AND k.sid IN (SELECT seen.id FROM seen)
$$;

-- Where the setups a caller is offered tools from are in force on its side (the caller, its groups at any depth, "all"): for each landing, the
-- place, the package's name there, and the place's body only where the caller may see the place. A place the caller is not in gives no row.
-- The names a tool is called by are made from these (api/tools/tool_names.py).
CREATE FUNCTION core_tool_places(setups uuid[]) RETURNS TABLE (setup uuid, place uuid, package text, place_body text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT d.setup, d.scope, d.name, CASE WHEN public.core_may_see(d.scope) THEN (SELECT n.body FROM public.node n WHERE n.id = d.scope) END
    FROM public.landed d WHERE d.setup = ANY (setups) AND d.scope = ANY (public.core_groups())
   ORDER BY d.at, d.scope
$$;

-- Could these facts have moved anyone's list of tools? What can: a membership, a landing, a Tool, Setup or Collection edited (from or into
-- one of these kinds), ended or brought back, and a filing or a grant on a Tool or Setup or on something that holds one. The kinds are read
-- from node_now; what holds one is found once for all the facts, from every Tool and Setup up to what they are in. The stream asks it of
-- each window of changes (core_tools_moved, reading/stream-read.sql), with no caller.
CREATE FUNCTION core_tools_moved_by(facts public.fact[]) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH f AS MATERIALIZED (
    SELECT x.node, x.body->>'op' AS op, x.body->>'kind' AS k, x.body->>'side' AS side,
           CASE WHEN x.body->>'op' = 'node.edit' THEN public.b2_json(public.core_text_before(x.node, x.body))->>'kind' END AS was
      FROM unnest(facts) x WHERE x.source = 'core'),
  held AS MATERIALIZED (   -- what was filed or granted and has something in it
    SELECT DISTINCT f.node FROM f
     WHERE ((f.k = '5' AND f.side = 'src') OR (f.k IN ('2', '3') AND f.side = 'dst'))
       AND EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = f.node AND c.kind = 5))
  SELECT EXISTS (
    SELECT 1 FROM f LEFT JOIN public.node_now h ON h.node = f.node
     WHERE f.k IN ('1', '110')
        OR (f.op = 'node.edit' AND (h.kind IN ('Tool', 'Setup', 'Collection') OR f.was IN ('Tool', 'Setup', 'Collection')))
        OR (f.op IN ('node.end', 'node.unend') AND h.kind IN ('Tool', 'Setup', 'Collection'))
        OR (((f.k = '5' AND f.side = 'src') OR (f.k IN ('2', '3') AND f.side = 'dst')) AND h.kind IN ('Tool', 'Setup')))
    OR (EXISTS (SELECT 1 FROM held) AND EXISTS (   -- one join of two lists; OFFSET 0: from each Tool or Setup up, never down
          SELECT held.node FROM held
          INTERSECT
          SELECT up.anc FROM public.node_now t, LATERAL (SELECT c.anc FROM public.closure c WHERE c.node = t.node AND c.kind = 5 OFFSET 0) up
           WHERE t.kind IN ('Tool', 'Setup')))
$$;

-- Which of these records a Setup holds (filed in it now), whoever may see the Setup: what a release brought is never a person's own
-- (api/tools/operator_records.py by_a_person).
CREATE FUNCTION core_setup_holds(ids uuid[]) RETURNS SETOF uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT l.src FROM public.link l JOIN public.node_now h ON h.node = l.dst AND h.kind = 'Setup'
   WHERE l.src = ANY (ids) AND l.kind = 5 AND (l.until IS NULL OR l.until > now()) $$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_tools_offered(), core_tool_places(uuid[]), core_setup_holds(uuid[]) TO core_app;
