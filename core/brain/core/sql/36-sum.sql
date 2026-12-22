-- core/sql/36-sum.sql · schema step 26: core_sum, the sum of one numeric field over the nodes linked to a node by one kind, counting
-- only what a named group wrote (25 Nov 2026; the total is derived, never stored).
--   A member counts only when ALL are true:
--     1. the link that joins it to the node is of the kind named, and was written (link.by) by the group or a member of it;
--     2. the member was created (core_creator.holder, 25-authority) by the group or a member of it;
--     3. its current revision was written (node.by) by the group or a member of it, so a later edit by anyone else stops it counting;
--     4. the caller may see it (an aggregate never reports what the caller could not read one by one);
--     5. its body is a JSON object, of the kind named when one is named (body.kind), whose field is a JSON number.
--   1–3 are why a node someone outside the group writes and links there is never summed: its writer is not in
--   the group. A member that passes 1–4 and is of the kind named but whose field is not a number is counted in `skipped`.
--   "By the group" is the group itself, a member of it (closure kind 1, any depth), or a holder of a live change grant on it (its
--   admins, directly or through a group they are in): the same check as brain-api's op_writer. Grants (kinds 1, 2, 3) are
--   never summed over.
--   No caller, or a node the caller may not see: no row (the API answers 404, as for any node it may not see). The same for a
--   group the caller may not see: whether someone is in a group is answered only to who may see that group (08-walls), so
--   a sum over a hidden group would tell membership. A member of the group
--   (or a holder of change on it) is answered too: it learns only its own membership, which it already knows.
SET ROLE core_owner;

CREATE FUNCTION core_in_group(w uuid, grp uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT w IS NOT NULL AND (w = grp
    OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = w AND c.kind = 1 AND c.anc = grp)
    OR EXISTS (SELECT 1 FROM public.link a WHERE a.dst = grp AND a.kind = 3 AND (a.until IS NULL OR a.until > now())
                AND a.src = ANY (ARRAY(SELECT w UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = w AND c.kind = 1))))
$$;
REVOKE EXECUTE ON FUNCTION core_in_group(uuid, uuid) FROM PUBLIC;     -- core_sum's own check; a membership is never answered alone

CREATE FUNCTION core_sum(x uuid, k smallint, outward boolean, field text, grp uuid, mkind text)
RETURNS TABLE (total numeric, counted bigint, skipped bigint)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
BEGIN
  IF me IS NULL OR x IS NULL OR grp IS NULL OR field IS NULL OR k IS NULL OR k IN (1, 2, 3) OR NOT public.core_may_see(x) OR NOT public.core_may_see(grp) THEN RETURN; END IF;   -- review core-fg #1: only who may see the group (never a member alone: that would probe others' membership)
  RETURN QUERY
    WITH m AS (
      SELECT l.dst AS id FROM public.link l WHERE outward AND l.src = x AND l.kind = k AND public.core_in_group(l.by, grp)
      UNION ALL
      SELECT l.src FROM public.link l WHERE NOT outward AND l.dst = x AND l.kind = k AND public.core_in_group(l.by, grp)),
    q AS (
      SELECT CASE WHEN left(ltrim(n.body), 1) = '{' AND pg_input_is_valid(n.body, 'jsonb') THEN n.body::jsonb END AS b
        FROM m JOIN public.node n ON n.id = m.id
        JOIN public.core_creator cr ON cr.node = n.id
       WHERE public.core_in_group(cr.holder, grp) AND public.core_in_group(n.by, grp) AND public.core_may_see(n.id)),
    r AS (
      SELECT q.b, coalesce(jsonb_typeof(q.b -> field) = 'number', false) AS num FROM q
       WHERE q.b IS NOT NULL AND (mkind IS NULL OR q.b ->> 'kind' = mkind))
    SELECT coalesce(sum((r.b ->> field)::numeric) FILTER (WHERE r.num), 0), count(*) FILTER (WHERE r.num), count(*) FILTER (WHERE NOT r.num)
      FROM r;
END$$;
GRANT EXECUTE ON FUNCTION core_sum(uuid, smallint, boolean, text, uuid, text) TO core_app;
