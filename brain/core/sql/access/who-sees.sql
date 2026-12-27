-- The access check, in one place, as functions with the owner's rights.
--
-- A caller may see a node when a live see or change link goes from the caller's side to the node or to a collection the node is in.
-- The caller's side is the caller, every group it is a member of (at any depth), and "all". change includes see.
-- A grant on a group does not reach its members' own nodes. A grant held by a collection gives nothing to what is in it.
-- A caller whose own node has ended has no side: it sees and changes nothing (records/ends.sql).
--
-- No function here takes a caller id: the caller is read from core.caller. None returns a body, a grant or a membership. With no
-- caller set the answer is false, or no rows. A node that does not exist answers the same as one the caller may not see.
-- Every table is named with its schema and the search path is pinned, so a temporary table cannot stand in for one.
SET ROLE core_owner;

-- The caller's side: the caller, every group the caller is a member of, and "all". Used by the walls, once per query.
CREATE FUNCTION core_groups() RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN '{}'::uuid[]; END IF;   -- an ended caller's side is empty
  RETURN ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
               UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
END$$;

-- True when this transaction's caller is an ended node. Read as the owner, so the policy on node_end does not apply.
-- plpgsql, not sql: an sql body with SET is not cached between calls.
CREATE FUNCTION core_caller_ended() RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = nullif(current_setting('core.caller', true), '')::uuid);
END$$;

-- core_may_see(node), core_may_change(node): one body, two kind ranges. Two spellings in it matter and must not be "tidied":
--   COALESCE(a.src, a.src)   the pin: it stops the planner from starting at everything the caller's groups hold (for "all": every public
--                            node) and makes it start from the node's own few grants
--   a.kind BETWEEN lo AND 3  never `IN (2,3)`: BETWEEN keeps the kind inside the index condition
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
          AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = me));   -- an ended caller may nothing
    END$$ $f$, split_part(t, ':', 1), split_part(t, ':', 2));
  END LOOP;
END$do$;

-- ---- The same answer for many nodes at once
-- The ids among these the caller may see: core_may_see's rule for each, in one call, with the caller's side worked out once. The same two
-- pins. No caller, or NULL: none. NULLs and repeats are dropped, and the answer has no order.
CREATE FUNCTION core_may_see_any(ids uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_generic_plan AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[];
BEGIN
  IF me IS NULL OR ids IS NULL OR public.core_caller_ended() THEN RETURN '{}'::uuid[]; END IF;
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN ARRAY(SELECT DISTINCT u.x FROM unnest(ids) u(x) WHERE u.x IS NOT NULL AND EXISTS (SELECT 1 FROM public.link a
    WHERE a.dst = ANY (ARRAY[u.x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = u.x AND c.kind = 5))
      AND a.kind BETWEEN 2 AND 3
      AND COALESCE(a.src, a.src) = ANY (g)
      AND (a.until IS NULL OR a.until > now())));
END$$;

-- The ids among these the caller may see, each with whether it may also change it: one probe an id, whose highest kind answers both. The
-- core's own functions read rights through this one; the application is not given it, since core_may_see_any and core_may_change say the same.
CREATE FUNCTION core_access(ids uuid[]) RETURNS TABLE (id uuid, chg boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[];
BEGIN
  IF me IS NULL OR ids IS NULL OR public.core_caller_ended() THEN RETURN; END IF;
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

-- The nodes in the caller's own space, newest first by id, below the cursor `before` (NULL: from the top), at most 500: what is granted
-- to the caller or to a group it is in (not to "all"), directly or through a collection at any depth.
-- Direct grants are read in two passes. The first reads the newest grants of each group, and the lim-th newest of those is a floor; the
-- second scans only the groups that reach the floor, and only down to it. The few granted collections come from cgrant
-- (reading/index-collections.sql), and each gives its newest contents from closure.
-- The collection test is OFFSET 0 on purpose: one index probe a row, where a semi-join would hash every grant.
CREATE FUNCTION core_list(before uuid, lim int) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        k int := least(greatest(coalesce(lim, 50), 0), 500);
        bf uuid := coalesce(before, 'ffffffff-ffff-ffff-ffff-ffffffffffff');
BEGIN
  IF me IS NULL OR k = 0 OR public.core_caller_ended() THEN RETURN; END IF;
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
             LATERAL (SELECT DISTINCT a.dst FROM public.link_grant a WHERE a.src = h.id AND a.dst < bf AND COALESCE(a.dst, a.dst) >= (SELECT b.b FROM b)   -- pin: the floor is no index key (link_back scanned every recent grant)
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

-- ---- Who may read one fact of a node the caller may see
-- The rule of the wall fact_see (access/walls.sql) for one fact on a node the caller may see: true when reading the fact also needs change on
-- its node. That is so for source confirm; and, unless it is a worker's record of a run, for the sources core, core:…,
-- consent and the reserved ones (core_reserved_source).
CREATE FUNCTION core_fact_change_only(source text, body jsonb, res text[]) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT source = 'confirm' OR (NOT coalesce(source = 'worker' AND (body->>'kind') = 'run', false)
         AND (source = 'core' OR left(source, 5) = 'core:' OR source = 'consent' OR source = ANY (res)))
$$;

-- ---- Other questions about rights
CREATE FUNCTION core_in_group(w uuid, grp uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT w IS NOT NULL AND (w = grp
    OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = w AND c.kind = 1 AND c.anc = grp)
    OR EXISTS (SELECT 1 FROM public.link a WHERE a.dst = grp AND a.kind = 3 AND (a.until IS NULL OR a.until > now())
                AND a.src = ANY (ARRAY(SELECT w UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = w AND c.kind = 1))))
$$;

-- The caller's own change on x, its own end left aside: core_may_change's answer read from links alone. The sweep (access/lost-rights.sql) reads it
-- as the writer, so the grants an ended writer gave stay. It answers about the caller only. COALESCE(a.src, a.src) is the pin explained
-- above.
CREATE FUNCTION core_may_change_kept(x uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.link a
    WHERE a.dst = ANY (ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5))
      AND a.kind = 3
      AND COALESCE(a.src, a.src) = ANY (ARRAY(SELECT nullif(current_setting('core.caller', true), '')::uuid
                             UNION ALL SELECT c.anc FROM public.closure c
                                        WHERE c.node = nullif(current_setting('core.caller', true), '')::uuid AND c.kind = 1
                             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid))
      AND (a.until IS NULL OR a.until > now()))
$$;

-- The caller has change on group g or is a member of it, its own end left aside. The API's public reads ask this, so ending a writer does
-- not unpublish what it wrote. Read as the owner: no wall decides it. Every other check of a writer goes through the walls, where an
-- ended caller has nothing.
CREATE FUNCTION core_writer_kept(g uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_may_change_kept(g)
      OR EXISTS (SELECT 1 FROM public.closure c
                  WHERE c.node = nullif(current_setting('core.caller', true), '')::uuid AND c.kind = 1 AND c.anc = g)
$$;

-- When the caller's change on x ended, else NULL.
--   x is seen      the latest past end of a change grant from the caller's side on x or on a collection x is in, or the latest removal of
--                  the caller from a group that still has a live change grant there (read from the change record's two halves)
--   x is not seen  only the caller's own grants there whose end has passed. The caller can already read those links, so this says nothing
--                  that "not found" hides
CREATE FUNCTION core_grant_ended(x uuid) RETURNS timestamptz LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); xs uuid[];
BEGIN
  IF x IS NULL OR public.core_may_change(x) THEN RETURN NULL; END IF;
  xs := ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5);
  IF NOT public.core_may_see(x) THEN
    RETURN (SELECT max(a.until) FROM public.link a WHERE a.dst = ANY (xs) AND a.kind IN (2, 3) AND a.src = me AND a.until <= now());
  END IF;
  IF public.core_rights_read_rows() THEN       -- the last time the caller left a group that still holds a live change grant here
    RETURN GREATEST(
      (SELECT max(a.until) FROM public.link a
        WHERE a.dst = ANY (xs) AND a.kind = 3 AND a.src = ANY (public.core_groups()) AND a.until <= now()),
      (SELECT max(r.removed_at) FROM public.link g JOIN public.right_end r ON r.holder = me AND r.node = g.src AND r.kind = 1
        WHERE g.dst = ANY (xs) AND g.kind = 3 AND (g.until IS NULL OR g.until > now()) AND NOT g.src = ANY (public.core_groups())));
  END IF;
  RETURN GREATEST(
    (SELECT max(a.until) FROM public.link a
      WHERE a.dst = ANY (xs) AND a.kind = 3 AND a.src = ANY (public.core_groups()) AND a.until <= now()),
    (SELECT max(m.at) FROM public.fact m
      WHERE m.node = me AND m.source = 'core' AND m.body->>'op' = 'link.remove' AND m.body->>'side' = 'src' AND m.body->>'kind' = '1'
        AND EXISTS (SELECT 1 FROM public.link g, public.fact h
                     WHERE g.dst = ANY (xs) AND g.kind = 3 AND (g.until IS NULL OR g.until > now()) AND NOT g.src = ANY (public.core_groups())
                       AND h.node = g.src AND h.source = 'core' AND h.body->>'op' = 'link.remove' AND h.body->>'side' = 'dst'
                       AND h.body->>'kind' = '1' AND h.body->>'lid' = m.body->>'lid')));
END$$;

-- ---- Who else would read it
-- True when everyone who may see one of the targets may see every source too, for at least as long: so what the caller read in the
-- sources may be written into the targets. personal: nobody but the caller may see a target. Only the yes or no leaves this function,
-- never a holder or a collection; a collection the caller may not see counts too.
CREATE FUNCTION core_audience_allows(sources uuid[], targets uuid[], personal boolean)
RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE me uuid := public.core_caller();
        everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001';
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR personal IS NULL
     OR coalesce(cardinality(sources), 0) = 0 OR coalesce(cardinality(targets), 0) = 0
     OR array_position(sources, NULL::uuid) IS NOT NULL OR array_position(targets, NULL::uuid) IS NOT NULL
     OR EXISTS (SELECT 1 FROM unnest(sources || targets) x WHERE NOT public.core_may_see(x))
  THEN RETURN false; END IF;
  -- Compare the grant principals, including memberships at this snapshot.
  -- A recipient's access must expire no later than its coverage on every source.
  -- A group itself must be covered, not just its currently visible members.
  RETURN NOT EXISTS (
    WITH paths AS (
      SELECT x AS id, x AS container FROM unnest(sources || targets) x
      UNION
      SELECT c.node, c.anc FROM public.closure c WHERE c.kind = 5 AND c.node = ANY(sources || targets)
    ), rights AS MATERIALIZED (
      SELECT p.id, l.src AS holder, max(coalesce(l.until, 'infinity'::timestamptz)) AS expires
      FROM paths p JOIN public.link l ON l.dst = p.container
      WHERE l.kind IN (2,3) AND (l.until IS NULL OR l.until > now())
      GROUP BY p.id, l.src
    ), recipients AS (
      SELECT r.holder AS who, r.expires FROM rights r WHERE r.id = ANY(targets)
      UNION
      SELECT c.node, r.expires FROM rights r JOIN public.closure c ON c.anc = r.holder AND c.kind = 1
      WHERE r.id = ANY(targets)
    )
    SELECT 1 FROM recipients d CROSS JOIN unnest(sources) s
    WHERE d.who <> me AND (personal OR NOT EXISTS (
      SELECT 1 FROM rights r WHERE r.id = s AND r.expires >= d.expires AND
        (r.holder IN (everyone, d.who) OR EXISTS (
          SELECT 1 FROM public.closure c WHERE c.kind = 1 AND c.node = d.who AND c.anc = r.holder
        ))
    ))
  );
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_groups(), core_caller_ended(), core_may_see_any(uuid[]), core_list(uuid, int), core_writer_kept(uuid),
  core_grant_ended(uuid), core_audience_allows(uuid[], uuid[], boolean), core_may_see(uuid), core_may_change(uuid)
 TO core_app;
