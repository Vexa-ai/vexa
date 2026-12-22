-- deploy/migrations/3.sql · step 2 -> 3: core_search as A8's merge with early stop (core/sql/12-search.sql), nothing else.
-- Same signature and grant; CREATE OR REPLACE keeps owner and grants. Code of step 1 on runs unchanged on it.
-- from_sql: bc3607394f8c46f2
-- compat_min: 1
SET ROLE core_owner;
CREATE OR REPLACE FUNCTION core_search(q text, lim int) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        k int := least(greatest(coalesce(lim, 20), 0), 500);
        ts text[] := public.core_terms(q);
        ks uuid[]; bx uuid[]; got uuid[]; ncand int;
BEGIN
  IF me IS NULL OR k = 0 OR cardinality(ts) = 0 THEN RETURN; END IF;
  ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
              UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  bx := ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                 AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst AND (a.until IS NULL OR a.until > now())));
  -- fast pass
  WITH cand AS MATERIALIZED (
      SELECT DISTINCT x.node FROM unnest(ks || bx) kk(id), LATERAL (
        SELECT s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = ts[1]
           AND NOT EXISTS (SELECT 1 FROM unnest(ts[2:]) w(t)
                            WHERE NOT EXISTS (SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.node = s.node))
         ORDER BY s.node DESC LIMIT k) x)
  SELECT ARRAY(SELECT c.node FROM (SELECT cand.node FROM cand ORDER BY cand.node DESC OFFSET 0) c WHERE public.core_may_see(c.node) LIMIT k),
         (SELECT count(*) FROM cand)
    INTO got, ncand;
  IF cardinality(got) = k OR cardinality(got) = ncand THEN RETURN QUERY SELECT unnest(got); RETURN; END IF;
  -- exact pass: some candidate failed the check and fewer than k passed
  RETURN QUERY
    WITH keys AS MATERIALIZED (SELECT u.id, false AS box FROM unnest(ks) u(id) UNION SELECT u.id, true FROM unnest(bx) u(id)),
    cand AS MATERIALIZED (
      SELECT DISTINCT x.node FROM keys, LATERAL (
        SELECT s.node FROM public.search_idx s
         WHERE s.key = keys.id AND s.term = ts[1]
           AND NOT EXISTS (SELECT 1 FROM unnest(ts[2:]) w(t)
                            WHERE NOT EXISTS (SELECT 1 FROM public.search_idx s2 WHERE s2.key = keys.id AND s2.term = w.t AND s2.node = s.node))
           AND CASE WHEN keys.box THEN EXISTS (SELECT 1 FROM public.closure c WHERE c.node = s.node AND c.kind = 5 AND c.anc = keys.id)
                    ELSE EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = keys.id AND a.dst = s.node AND (a.until IS NULL OR a.until > now())) END
         ORDER BY s.node DESC LIMIT k) x)
    SELECT c.node FROM (SELECT cand.node FROM cand ORDER BY cand.node DESC OFFSET 0) c WHERE public.core_may_see(c.node) LIMIT k;
END$$;
RESET ROLE;
