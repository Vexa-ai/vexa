-- core/sql/05-access.sql · THE ACCESS CHECK, in one place, as functions with the owner's rights.
-- A caller may see a node when a `see` or `change` link, not past its end time, goes from the caller, any group the caller is a
-- member of (closure kind 1), or "all", to the node or any collection the node is in (closure kind 5). `change` includes `see`.
-- A grant on a group does not reach its members' own nodes. A grant held by a collection gives nothing to what is in it.
--
-- Proven by: A1 (the shape must start from the node's own grants), A16 (the split), A9b way (a) (these functions under walls;
-- known, accepted cost: up to 2.3 times on the cheapest reads), A3 (list: two passes with a floor, plus one small index),
-- A10 and A12 (how the shape is pinned, below).
--
-- No function takes a caller id: the caller is read from the transaction setting core.caller. None returns a body, a grant or a
-- membership. With no caller set: false, or no rows. A node that does not exist answers the same as one the caller may not see.
-- Every table is named with its schema and the search path is pinned, so a temporary table cannot stand in for one.
SET ROLE core_owner;

-- The caller's side: the caller, every group the caller is a member of, and "all". Used by the walls, once per query.
CREATE FUNCTION core_groups() RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN '{}'::uuid[]; END IF;   -- C16: an ended caller's side is empty
  RETURN ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
               UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
END$$;

-- core_may_see(node), core_may_change(node): one body, two kind ranges.
-- THE PINNED SHAPE. Two spellings matter and must not be "tidied":
--   COALESCE(a.src, a.src)   the pin: it stops the planner from starting at everything the caller's groups hold (for "all": every
--                            public node) and makes it start from the node's own few grants. It works for any id type
--                            (A1 wrote `a.src + 0`, which uuid does not have; A10 proved this spelling).
--   a.kind BETWEEN lo AND 3  never `IN (2,3)`: BETWEEN keeps the kind inside the index condition (A12 finding 3).
DO $do$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['see:2', 'change:3'] LOOP
    EXECUTE format($f$
    CREATE FUNCTION core_may_%1$s(x uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
    BEGIN
      IF me IS NULL OR x IS NULL THEN RETURN false; END IF;
      RETURN EXISTS (SELECT 1 FROM public.link a
        WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
          AND a.kind BETWEEN %2$s AND 3
          AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                                                  UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid))
          AND (a.until IS NULL OR a.until > now())
          AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = me));   -- C16: an ended caller may nothing
    END$$ $f$, split_part(t, ':', 1), split_part(t, ':', 2));
  END LOOP;
END$do$;

-- (pin: the box test is OFFSET 0, one index probe per cgrant row: as a semi-join it hashed every grant, 45 ms at 100k)
-- core_list(before, lim): ids in the caller's own space (granted to the caller or to a group the caller is a member of; not "all"),
-- newest first by id, below the cursor `before` (NULL = from the top), at most 500.
-- It lists what is granted directly AND what is in a collection the caller's side holds a live grant on (any depth), A5's shape:
-- the few granted collections come from cgrant (11-cgrant.sql, derived), and each gives its newest lim contents from closure kind 5.
-- Direct grants: two passes (A3). Pass 1: the newest m grants of each group; the lim-th newest of those is a floor.
-- Pass 2: only the groups that reach the floor are scanned, and only down to it.
CREATE FUNCTION core_list(before uuid, lim int) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        k int := least(greatest(coalesce(lim, 50), 0), 500);
        bf uuid := coalesce(before, 'ffffffff-ffff-ffff-ffff-ffffffffffff');
BEGIN
  IF me IS NULL OR k = 0 OR public.core_caller_ended() THEN RETURN; END IF;   -- C16
  RETURN QUERY
    WITH g AS MATERIALIZED (SELECT u.id FROM unnest(ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1)) u(id)),
    m AS MATERIALIZED (SELECT greatest(1, ceil(2.0 * k / greatest(1, (SELECT count(*) FROM g))))::int AS m),
    top AS MATERIALIZED (SELECT g.id, x.dst FROM g,
             LATERAL (SELECT DISTINCT a.dst FROM public.link_grant a WHERE a.src = g.id AND a.dst < bf AND (a.until IS NULL OR a.until > now())
                      ORDER BY a.dst DESC LIMIT (SELECT m.m FROM m)) x),
    b AS MATERIALIZED (SELECT coalesce((SELECT d.dst FROM (SELECT DISTINCT top.dst FROM top) d ORDER BY d.dst DESC OFFSET k - 1 LIMIT 1),
                                       '00000000-0000-0000-0000-000000000000') AS b),
    hot AS (SELECT DISTINCT top.id FROM top WHERE top.dst >= (SELECT b.b FROM b)),
    direct AS (SELECT DISTINCT x.dst FROM hot h,
             LATERAL (SELECT DISTINCT a.dst FROM public.link_grant a WHERE a.src = h.id AND a.dst < bf AND COALESCE(a.dst, a.dst) >= (SELECT b.b FROM b)   -- pin: the floor is no index key (A17: link_back scanned every recent grant)
                        AND (a.until IS NULL OR a.until > now())
                      ORDER BY a.dst DESC LIMIT k) x
             ORDER BY x.dst DESC LIMIT k),
    box AS (SELECT DISTINCT cg.dst FROM public.cgrant cg JOIN g ON cg.src = g.id
             WHERE EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst AND (a.until IS NULL OR a.until > now()) OFFSET 0)),
    inbox AS (SELECT x.node AS dst FROM box,
             LATERAL (SELECT c.node FROM public.closure c WHERE c.anc = box.dst AND c.kind = 5 AND c.node < bf ORDER BY c.node DESC LIMIT k) x)
    SELECT u.dst FROM (SELECT direct.dst FROM direct UNION SELECT inbox.dst FROM inbox) u
    ORDER BY u.dst DESC LIMIT k;
END$$;

GRANT EXECUTE ON FUNCTION core_groups(), core_may_see(uuid), core_may_change(uuid), core_list(uuid, int) TO core_app;
