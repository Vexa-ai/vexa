-- deploy/migrations/102.sql . step 101 -> 102 (core/sql/93-sight-gone.sql, sight-gone, 17 Dec 2026), **NODATA**: speed.
-- The worker's sight net (core/api/connections.py NET_SQL) read the newest grant-sight mark of each see link, and each mark's Grant's
-- state, as core_app through fact_see: under that policy no body->>... condition is an index condition (->> is not leakproof),
-- so every probe walked all the record's facts and judged each by the policy (17 Dec, the running brain: the net hit the 30 s
-- statement timeout; on a bench host, 300k marks and 300k other facts on one record, 30 see links: 25.3 s). Now one call per see link decides
-- it here, with the access judged once per node, by the same two functions as the node read: the caller may see the record
-- (core_access), and a change-only fact (core_fact_change_only) is read only when the caller may change its node; the same for the
-- Grant's node and its state facts. So it reads no fact fact_see would hide from the caller. -> the Grant's id when the newest mark
-- of (x, grp) by src is not dropped and its Grant has ended or is revoked or expired; else NULL. Bench host, same data, as core_app:
-- 25.3 s -> 15 ms, the same answer.
-- One function added, owned by core_owner, executable by core_app only; no table, column, index, stored value or policy touched.
-- Code: brain-api of this step calls it; code of steps 56..101 does not, so on it all is as at step 101.
-- Undo: DROP FUNCTION core_sight_gone(uuid, uuid, text), with brain-api of step 101.
-- from_sql: 14e4b2ffb53a477d
-- compat_min: 56
SET ROLE core_owner;

CREATE FUNCTION core_sight_gone(x uuid, grp uuid, src text) RETURNS uuid
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE c boolean; cg boolean; res text[]; b jsonb; g uuid;
BEGIN
  IF x IS NULL OR grp IS NULL OR src IS NULL THEN RETURN NULL; END IF;
  SELECT a.chg INTO c FROM public.core_access(ARRAY[x]) a;
  IF NOT FOUND THEN RETURN NULL; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  SELECT f.body INTO b FROM public.fact f
   WHERE f.node = x AND f.body->>'kind' = src AND f.source = src AND f.body->>'group' = grp::text
     AND (c OR NOT public.core_fact_change_only(f.source, f.body, res))
   ORDER BY f.at DESC, f.id DESC LIMIT 1;
  IF b IS NULL OR b ? 'dropped' OR jsonb_typeof(b->'grant') IS DISTINCT FROM 'string'
     OR b->>'grant' !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN RETURN NULL; END IF;
  g := (b->>'grant')::uuid;
  SELECT a.chg INTO cg FROM public.core_access(ARRAY[g]) a;
  IF NOT FOUND THEN RETURN NULL; END IF;
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = g)
     OR EXISTS (SELECT 1 FROM public.fact r WHERE r.node = g AND r.body->>'kind' = 'grant' AND r.body->>'state' IN ('revoked', 'expired')
                AND (cg OR NOT public.core_fact_change_only(r.source, r.body, res))) THEN
    RETURN g;
  END IF;
  RETURN NULL;
END$$;
REVOKE ALL ON FUNCTION core_sight_gone(uuid, uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_sight_gone(uuid, uuid, text) TO core_app;
RESET ROLE;
