-- What         the caller's own keys no longer read every collection of the brain
-- Rows         none is written, changed or deleted by the step
-- Access       nobody gains or loses a key: the function returns the same set as before for every caller and every value of gone. The
--              setup links of a caller that point at a Collection were taken out after the fact before, and are left out at once now
-- Way back     a new step with core_find_keys of step 136, copied from reading/find.sql as it was there
-- from_sql: 6b1a62e7d30e35b0
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_find_keys(me uuid, gone boolean) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE side uuid[] := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                             UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
BEGIN
  RETURN side || ARRAY(
    SELECT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (side)
       AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                     AND (a.until IS NULL OR a.until > now()))
    EXCEPT (SELECT x.dst FROM public.link_other x WHERE x.src = ANY (side) AND x.kind = 110 AND gone IS NOT TRUE
              AND NOT EXISTS (SELECT 1 FROM public.record_head h WHERE h.node = x.dst AND h.kind = 'Collection')
            EXCEPT SELECT d.setup FROM public.landed d WHERE d.scope = ANY (side)));
END$$;
