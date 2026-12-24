-- deploy/migrations/26.sql · step 25 -> 26 (core/sql/36-sum.sql and core/sql/37-space-keys.sql): two additive pieces in one step.
-- (a) core_sum, the sum of one numeric field over a node's linked members, counting only what a named group linked, created and last
-- wrote, and the caller may see (R31): functions core_in_group, core_sum. (b) a node at a key in a group's key space, made only
-- by a member of that group; the group has change on it: functions core_space_key_id, core_node_space_key. Writes NO stored row:
-- four CREATE FUNCTION, REVOKE and GRANT; no table, column, index, policy or trigger change.
-- from_sql: ebeac23de3c24dd0
-- compat_min: 19
-- renumbered 25 Nov 2026: (a) was step 22, (b) was step 23; production was already at 25 (steps 22-25
-- are publishing, bounded callers, confirm, database CPU), so both land after them as one step 26. Bodies unchanged, (a) then (b).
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

-- (b) space keys (was step 23)

CREATE FUNCTION core_space_key_id(space uuid, key text) RETURNS uuid LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE h bytea;
BEGIN
  IF space IS NULL THEN RAISE EXCEPTION 'a space is a node id' USING ERRCODE = '22023'; END IF;
  IF key IS NULL OR length(key) = 0 OR length(key) > 200 THEN RAISE EXCEPTION 'a key is 1 to 200 characters' USING ERRCODE = '22023'; END IF;
  h := substring(sha256(convert_to('4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12:space:' || space::text || ':' || key, 'UTF8')) from 1 for 16);
  h := set_byte(h, 6, (get_byte(h, 6) & 15) | 128);     -- uuid v8
  h := set_byte(h, 8, (get_byte(h, 8) & 63) | 128);     -- variant 10
  RETURN encode(h, 'hex')::uuid;
END$$;

-- -> (id, created): created false when the node at this space key already exists (nothing written)
CREATE FUNCTION core_node_space_key(space uuid, key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid; r uuid;
BEGIN
  IF NOT public.core_in_group(me, space) THEN
    RAISE EXCEPTION 'only a member of the group writes a node in its key space' USING ERRCODE = '42501';
  END IF;
  k := public.core_space_key_id(space, key);
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  IF r IS NOT NULL THEN
    INSERT INTO public.link (src, dst, kind) VALUES (space, k, 3);   -- the group has change; by = the caller, the creator
    DELETE FROM public.link l WHERE l.src = me AND l.dst = k AND l.kind = 3;   -- and the maker's own change goes: it edits
                                                                        -- through the group, so leaving the group stops it
  END IF;
  id := k; created := r IS NOT NULL; RETURN NEXT;
END$$;

REVOKE EXECUTE ON FUNCTION core_space_key_id(uuid, text), core_node_space_key(uuid, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_space_key_id(uuid, text), core_node_space_key(uuid, text, text) TO core_app;
