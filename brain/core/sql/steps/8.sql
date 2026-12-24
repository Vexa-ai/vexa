-- deploy/migrations/8.sql · DRAFT NUMBER (walk-choice): the step number is assigned at landing (G12 also wants 8); renumber =
-- rename this file to <n>.sql, set from_sql to step n-1's hash, and fix the ledger line in deploy/SCHEMA_SQL + deploy/SCHEMA_SEQ.
-- step 7 -> 8, two functions, same signatures (CREATE OR REPLACE keeps owner and grants; code of step 1 on runs on it):
--   core/sql/15-walk.sql core_walk_step: the grant-driven path is chosen by the caller's own-side candidates (fixed bound 2000)
--     against x's links, not the per-call cap; "all"'s grants are read only inside x's link range, at most cap per call;
--     core_may_see runs only on candidates x links to (A12 regression 21 Nov; A17).
--   core/sql/05-access.sql core_list: pass 2's floor pinned with COALESCE(a.dst, a.dst), as 05 already does (A17: 26x at 10k);
--     the box test (a cgrant row's grant still live) is OFFSET 0, one probe per row (as a semi-join it hashed every grant).
--   The same OFFSET 0 pin on the box test in core_walk_step's collection candidates.
-- from_sql: 4c8e1ab1ba26ff71
-- compat_min: 1
SET ROLE core_owner;
CREATE OR REPLACE FUNCTION core_list(before uuid, lim int) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        k int := least(greatest(coalesce(lim, 50), 0), 500);
        bf uuid := coalesce(before, 'ffffffff-ffff-ffff-ffff-ffffffffffff');
BEGIN
  IF me IS NULL OR k = 0 THEN RETURN; END IF;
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
CREATE OR REPLACE FUNCTION core_walk_step(x uuid, k smallint, outward boolean, after uuid, lim int, cap int)
RETURNS TABLE (node uuid, seen boolean, more boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
SET plan_cache_mode = force_generic_plan   -- plans that do not depend on "all"'s size: a custom plan, seeing "all" or the hub's range as
AS $$                                      -- many rows, took the dst-first index for "all"'s range read (A17 100k: every grant in range)
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid; c int := greatest(least(coalesce(cap, 2000), 20000), 1);
        lo uuid := coalesce(after, '00000000-0000-0000-0000-000000000000'::uuid); n int; nc int; nl int; ca uuid[]; aa uuid[];
        mn uuid; mx uuid; hi uuid; cut boolean := false;
        allid constant uuid := '00000000-0000-0000-0000-000000000001';
        bound constant int := 2000;   -- fixed: the own-side candidate count the grant-driven path may walk
BEGIN
  IF me IS NULL THEN RETURN; END IF;
  IF outward THEN SELECT count(*) INTO n FROM (SELECT 1 FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo LIMIT c + 1) s;
  ELSE            SELECT count(*) INTO n FROM (SELECT 1 FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo LIMIT c + 1) s; END IF;
  IF n > c THEN
    WITH g AS MATERIALIZED (SELECT me AS id UNION SELECT cl.anc FROM public.closure cl WHERE cl.node = me AND cl.kind = 1),
    gc AS MATERIALIZED (SELECT id FROM g UNION SELECT allid),
    cand AS (SELECT x.id FROM g CROSS JOIN LATERAL (SELECT a.dst AS id FROM public.link_grant a   -- per holder on link_grant_list:
               WHERE (a.src, a.dst) > (g.id, lo) AND a.src = g.id AND (a.until IS NULL OR a.until > now())) x   -- a join seq-scanned every grant (A17 100k)
             UNION ALL SELECT cl.node FROM public.cgrant cg JOIN gc ON cg.src = gc.id JOIN public.closure cl ON cl.anc = cg.dst AND cl.kind = 5 AND cl.node > lo
              WHERE EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst AND (a.until IS NULL OR a.until > now()) OFFSET 0))
    SELECT array_agg(DISTINCT q.id), count(*) INTO ca, nc FROM (SELECT id FROM cand LIMIT bound + 1) q;   -- UNION ALL: an upper bound
    IF nc <= bound THEN   -- fewer own candidates than links? count x's links only up to nc + 1
      IF outward THEN SELECT count(*) INTO nl FROM (SELECT 1 FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo LIMIT nc + 1) s;
      ELSE            SELECT count(*) INTO nl FROM (SELECT 1 FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo LIMIT nc + 1) s; END IF;
    END IF;
    IF nc <= bound AND nl > nc THEN
      ca := coalesce(ca, '{}');
      -- "all"'s part: only ids inside x's link range after lo, in id order, at most c per call
      IF outward THEN
        SELECT l.dst INTO mn FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo ORDER BY l.dst LIMIT 1;
        SELECT l.dst INTO mx FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo ORDER BY l.dst DESC LIMIT 1;
      ELSE
        SELECT l.src INTO mn FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo ORDER BY l.src LIMIT 1;
        SELECT l.src INTO mx FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo ORDER BY l.src DESC LIMIT 1;
      END IF;
      aa := ARRAY(SELECT a.dst FROM public.link_grant a   -- the row bound only link_grant_list (src, dst) serves, with src = and the
                    WHERE (a.src, a.dst) >= (allid, mn) AND a.src = allid AND a.dst <= mx   -- upper bound as its stop keys; plain dst bounds
                    AND (a.until IS NULL OR a.until > now()) ORDER BY a.src, a.dst LIMIT c + 1);   -- took the dst-first index (A17 100k)
      IF cardinality(aa) > c THEN cut := true; hi := aa[c]; aa := aa[1:c]; END IF;
      IF outward THEN
        RETURN QUERY WITH m AS MATERIALIZED (SELECT DISTINCT u.id FROM unnest(ca || aa) u(id)   -- linked first: core_may_see only on
                       CROSS JOIN LATERAL (SELECT 1 FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst = u.id LIMIT 1) e   -- x's links; one probe each
                       WHERE hi IS NULL OR u.id <= hi),
          v AS (SELECT m.id FROM m WHERE public.core_may_see(m.id))
          SELECT w.id, w.s, cut FROM (SELECT v.id, true AS s FROM v
                                      UNION ALL SELECT hi, false WHERE cut AND NOT EXISTS (SELECT 1 FROM v WHERE v.id = hi)) w ORDER BY w.id;
      ELSE
        RETURN QUERY WITH m AS MATERIALIZED (SELECT DISTINCT u.id FROM unnest(ca || aa) u(id)
                       CROSS JOIN LATERAL (SELECT 1 FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src = u.id LIMIT 1) e
                       WHERE hi IS NULL OR u.id <= hi),
          v AS (SELECT m.id FROM m WHERE public.core_may_see(m.id))
          SELECT w.id, w.s, cut FROM (SELECT v.id, true AS s FROM v
                                      UNION ALL SELECT hi, false WHERE cut AND NOT EXISTS (SELECT 1 FROM v WHERE v.id = hi)) w ORDER BY w.id;
      END IF;
      RETURN;
    END IF;
  END IF;
  IF outward THEN
    RETURN QUERY SELECT s.dst, public.core_may_see(s.dst), n > c FROM (SELECT l.dst FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo ORDER BY l.dst LIMIT c) s ORDER BY s.dst;
  ELSE
    RETURN QUERY SELECT s.src, public.core_may_see(s.src), n > c FROM (SELECT l.src FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo ORDER BY l.src LIMIT c) s ORDER BY s.src;
  END IF;
END$$;
RESET ROLE;
