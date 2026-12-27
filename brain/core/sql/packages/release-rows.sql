-- What an install reads of a record's names and hands, for packages/apply.sql and release.sql.
SET ROLE core_owner;

-- ---- Names and hands, read from their rows (node_key, node_hand, node_now)
-- The rows answer once both of their fills have ended; until then the readers below read the history, as before. A fill that has
-- ended never starts again, so «on» is asked of the two settings themselves each time, and no value set in the session is taken for it.
-- «Off» is kept for the rest of the transaction: an install begun while a fill runs reads the history to its end. A session that sets
-- «off» itself only makes its readers read the history.
CREATE FUNCTION core_pkg_rows() RETURNS boolean LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF current_setting('core.pkg_rows', true) = 'off' THEN RETURN false; END IF;
  IF public.core_names_filled() AND public.core_now_filled() THEN RETURN true; END IF;
  PERFORM set_config('core.pkg_rows', 'off', true);
  RETURN false;
END$$;

-- The key a record was made at, as its create record says it: {key, space}, space only for a group's key space; NULL for none.
CREATE FUNCTION core_pkg_made_key(n uuid) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT jsonb_strip_nulls(jsonb_build_object('key', k.key, 'space', CASE WHEN NOT k.own THEN k.space END))
    FROM public.node_key k WHERE k.node = n AND k.how = 1 $$;

-- The operator now made n and wrote every one of its revisions, none of its edits under a cause (its create: core_apply_op_written).
CREATE FUNCTION core_pkg_op_wrote(n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.node m JOIN public.node_now w ON w.node = m.id
                   JOIN public.node_hand h ON h.node = m.id AND h.by = m.by AND h.made AND h.caused = 0
                  WHERE m.id = n AND m.by = (SELECT public.core_keeper_now()) AND h.edits = m.rev - 1 AND w.edits = m.rev - 1
                    AND NOT EXISTS (SELECT 1 FROM public.node_hand o WHERE o.node = n AND o.by <> m.by AND (o.made OR o.edits > 0))) $$;

-- A hand outside the place edited n.
CREATE FUNCTION core_pkg_edited_by_others(n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.node_hand h WHERE h.node = n AND h.edits > 0 AND NOT public.core_place_hand(h.by)) $$;

-- Statements on n by hands other than the operator now (place false) or outside the place (place true), up to 1,000.
CREATE FUNCTION core_pkg_said_by_others(n uuid, place boolean) RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT least(1000, coalesce(sum(h.said), 0)) FROM public.node_hand h
   WHERE h.node = n AND h.said > 0 AND CASE WHEN place THEN NOT public.core_place_hand(h.by) ELSE h.by <> (SELECT public.core_keeper_now()) END $$;
