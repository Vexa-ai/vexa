-- deploy/migrations/27.sql · step 26 -> 27 (core/sql/38-own-linked.sql): core_own_linked(x, k), the caller's own nodes linked to x by
-- kind k by the caller (body only where the caller wrote it last), in one indexed read. Writes NO stored row: one function
-- added. Catalog only; no table, column, index or policy is touched. Code of step 19 runs on it unchanged.
-- from_sql: 0a6d3b9ab391d6e3
-- compat_min: 19
-- renumbered 25 Nov 2026: written as step 26; step 26 here is the sum and the space keys. Body unchanged.
SET ROLE core_owner;

CREATE FUNCTION core_own_linked(x uuid, k smallint) RETURNS TABLE (id uuid, body text, mine boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH me AS (SELECT nullif(current_setting('core.caller', true), '')::uuid AS me)
  SELECT n.id, CASE WHEN n.by = me.me THEN n.body END, n.by = me.me FROM me, public.link l
    JOIN public.node n ON n.id = l.src
    JOIN public.core_creator cr ON cr.node = l.src
   WHERE l.dst = x AND l.kind = k AND l.by = me.me AND cr.holder = me.me AND k >= 100 AND public.core_may_see(x)
$$;
REVOKE ALL ON FUNCTION core_own_linked(uuid, smallint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_own_linked(uuid, smallint) TO core_app;
