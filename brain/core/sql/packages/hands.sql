-- Who made a record, at which key, and who wrote on it since: what an install reads of it (packages/apply-owners.sql, packages/release/*.sql).
SET ROLE core_owner;

-- ==== Hands: who wrote a package's records: the key a record was made at, and whose hands made and edited it,
-- read from their rows (node_key, node_now) and the facts (core_hand_acts)
-- The key a record was made at, from its row in node_key: {key, space}, space only for a group's key space; NULL for none.
CREATE FUNCTION core_pkg_made_key(n uuid) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT jsonb_strip_nulls(jsonb_build_object('key', k.key, 'space', CASE WHEN NOT k.own THEN k.space END))
    FROM public.node_key k WHERE k.node = n AND k.how = 1 $$;

-- The operator now made n and wrote every one of its revisions, none of its edits under a cause (its create: core_apply_op_written).
CREATE FUNCTION core_pkg_op_wrote(n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.node m JOIN public.node_now w ON w.node = m.id
                  WHERE m.id = n AND m.by = (SELECT public.core_keeper_now()) AND w.edits = m.rev - 1
                    AND EXISTS (SELECT 1 FROM public.core_hand_acts(n) a WHERE a.act = 'made' AND a.by = m.by)
                    AND NOT EXISTS (SELECT 1 FROM public.core_hand_acts(n) a WHERE a.act IN ('made', 'edit') AND (a.by <> m.by OR a.caused))) $$;

-- A hand outside the place edited n.
CREATE FUNCTION core_pkg_edited_by_others(n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_hand_acts(n) a WHERE a.act = 'edit' AND NOT public.core_place_hand(a.by)) $$;

-- Statements on n by hands other than the operator now (place false) or outside the place (place true), up to 1,000.
CREATE FUNCTION core_pkg_said_by_others(n uuid, place boolean) RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM (SELECT 1 FROM public.core_hand_acts(n) a WHERE a.act = 'said'
     AND CASE WHEN place THEN NOT public.core_place_hand(a.by) ELSE a.by <> (SELECT public.core_keeper_now()) END LIMIT 1000) x $$;
