-- NODATA: check audience inclusion inside a transaction.
-- from_sql: b9d3aa4fa1125973
-- compat_min: 56
-- Only a boolean leaves the owner boundary. Include every filing path, even
-- when the caller cannot see an ancestor. No holder or collection is returned.
SET ROLE core_owner;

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
REVOKE ALL ON FUNCTION core_audience_allows(uuid[],uuid[],boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_audience_allows(uuid[],uuid[],boolean) TO core_app;
