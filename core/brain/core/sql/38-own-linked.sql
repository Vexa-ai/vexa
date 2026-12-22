-- core/sql/38-own-linked.sql · schema step 27: core_own_linked(x, k), the caller's own nodes linked to x by kind k by the caller,
-- with their bodies, in one indexed read (25 Nov 2026: an index on (node, kind)).
-- Why: read as the caller through the walls, the nodes linked to one node cost in proportion to EVERY node the caller has a grant
-- on (the walls build a hash of the caller's grants per statement and merge across them): at 100,000 nodes held, 10,101 linked
-- nodes read in 860 ms on the stand (Postgres 17, 2 CPUs), too slow for a reader with a 1 s deadline under 16 callers.
-- What it answers: (id, body, mine) of each node n such that
--   1. a link n -> x of kind k (>= 100, never a grant or membership) exists and the caller wrote it (link.by);
--   2. the caller created n (core_creator.holder);
--   3. the caller may see x (core_may_see).
-- mine says whether the caller also wrote n's current revision (node.by); when it did not, body is NULL (someone else's text is never
-- returned) but the row is: a reader that sums such nodes must learn that one of its own was changed by another, not lose it silently.
-- Nothing someone else made or linked is ever in the answer. Each body returned is text the caller itself wrote last,
-- so no per-node visibility check is made: core_may_see_any over 10,000 ids cost 55 ms of a 125 ms read (stand, 25 Nov), and a
-- body the caller wrote is not news to it even if it later gave its own grant up. JIT is off for it: compiling took
-- ~240 ms of a 360 ms read at 10,000 rows. No caller, x unseen, or k < 100: no rows. Catalog only; no stored row.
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
