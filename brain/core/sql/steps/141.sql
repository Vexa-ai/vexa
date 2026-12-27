-- What         one function more: where the setups a caller is offered tools from are in force on its side, so that a tool of a group
--              whose name another tool has can be called by a full name made of its package and its place
-- Rows         none written, changed or deleted; no table, column, index, policy or trigger is made or changed
-- Access       nobody sees more or less. The function gives a landing only on the caller's own side (the caller, its groups, "all"),
--              whose tools the caller is offered already, and a place's body only where the caller may see the place
-- Way back     the program of step 136, which never calls it; the function may stay
-- from_sql: ebca7c7471b4c7c2
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_tool_places(setups uuid[]) RETURNS TABLE (setup uuid, place uuid, package text, place_body text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT d.setup, d.scope, d.name, CASE WHEN public.core_may_see(d.scope) THEN (SELECT n.body FROM public.node n WHERE n.id = d.scope) END
    FROM public.landed d WHERE d.setup = ANY (setups) AND d.scope = ANY (public.core_groups())
   ORDER BY d.at, d.scope
$$;

GRANT EXECUTE ON FUNCTION core_tool_places(uuid[]) TO core_app;
