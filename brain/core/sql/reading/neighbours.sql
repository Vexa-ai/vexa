-- One step of a walk: the links of one kind from or to x, after `after` in id order, each with the access check on its other end.
-- There are two ways to find them, both exact and in the same order:
--   by link    read at most `cap` links from x and check each. When there are more, the rows end at the cap and `more` is true
--   by grant   when x has more than `cap` links and the caller's own side reaches fewer candidates than that (counted up to 2,000): keep the
--              candidates x links to. The grants of "all" are read by id only inside the range of x's links, at most `cap` a call
-- A hidden row comes back with seen = false to the API alone, which never shows it: its cursor is sealed.
-- Known limits: a caller whose side holds more than 2,000 candidates falls back to the first way; many expired grants of "all" inside the
-- range are read unbounded.
SET ROLE core_owner;

CREATE FUNCTION core_walk_step(x uuid, k smallint, outward boolean, after uuid, lim int, cap int)
RETURNS TABLE (node uuid, seen boolean, more boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
SET plan_cache_mode = force_generic_plan   -- plans that do not depend on "all"'s size: a custom plan, seeing "all" or the hub's range as
AS $$                                      -- many rows, took the dst-first index for "all"'s range read (at 100,000 people: every grant in range)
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
               WHERE (a.src, a.dst) > (g.id, lo) AND a.src = g.id AND (a.until IS NULL OR a.until > now())) x   -- a join seq-scanned every grant (at 100,000 people)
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
                    AND (a.until IS NULL OR a.until > now()) ORDER BY a.src, a.dst LIMIT c + 1);   -- took the dst-first index (at 100,000 people)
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

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_walk_step(uuid, smallint, boolean, uuid, int, int) TO core_app;
