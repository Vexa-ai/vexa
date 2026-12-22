-- core/sql/15-walk.sql · one step of `walk` (A12's design; proven by core/api/walk_test.py, 20 Nov 2026; walk-choice 21 Nov).
-- core_walk_step(x, kind, outward, after, lim, cap): the links of one kind from (outward) or to x, after `after` in id order,
-- each with the access check (core_may_see) on its other end. Two ways to find them; both are exact and in the same order:
--   * link-driven: read at most `cap` links from x's index range and check each. When x has at most `cap` links after `after`,
--     this is the whole answer; otherwise the rows end at the cap and `more` is true (the caller resumes after the last row).
--   * grant-driven (the sparse case, A12's failure): when x has more than `cap` links but the caller's OWN side (the caller and
--     its groups, not "all": live grants, plus the contents of collections they or "all" hold grants on, the keys core_search
--     uses) reaches fewer candidates than x has links, counted up to a fixed bound of 2000 (never the per-call cap: a call's small
--     first cap must not hide a sparse case). "all"'s own grants are not enumerated (A17: they grow with every public node);
--     they are read by id only inside the range of x's links after `after`, at most `cap` of them per call. Candidates x links to
--     are kept, then checked (core_may_see only on those). When "all"'s part was cut at `cap`, rows stop at its last id h, `more`
--     is true, and h itself is returned as a hidden row (seen = false) if it is not a visible answer, so the caller resumes after h.
-- Hidden rows come back with seen = false only to the API, which never shows them (its cursor is sealed).
-- Two known limits (measured 21 Nov ~03:53Z, stand, walk_test's 100,000-link hub, page of 50 over HTTP):
--   (a) a caller whose own side holds more than 2,000 candidates falls back to link-driven, and the sparse case is slow again:
--       own side 102 -> 11.9 ms (0.67x dense, 100 examined); 1,900 -> 19.9 ms (1.12x); 2,500 -> 64.8 ms (3.90x dense), 2,000
--       examined for 3 results per call.
--   (b) "all"'s range read filters expiry before its LIMIT, so many expired "all" grants inside x's link range are read unbounded
--       (not measured; walk_test's expired cut-path case is exact, 400 + 428 expired grants in range).
SET ROLE core_owner;

CREATE FUNCTION core_walk_step(x uuid, k smallint, outward boolean, after uuid, lim int, cap int)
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
GRANT EXECUTE ON FUNCTION core_walk_step(uuid, smallint, boolean, uuid, int, int) TO core_app;
