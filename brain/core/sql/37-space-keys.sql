-- core/sql/37-space-keys.sql · schema step 26: a node at a key in a GROUP's key space, made only by a member of that group (25 Nov 2026:
-- one record per outside identity, found again by any member, e.g. one per run).
--
-- core_node_key (step 12) derives a key's id from the caller, so a key names a node only inside the caller's own space. Several
-- identities that act for one group (each automation has its own identity) need one shared space, so what one writes another finds
-- by the same key. The class stays closed at the root:
--   * core_space_key_id(space, key) = the first 16 bytes of sha256( '4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12' || ':space:' || <space uuid,
--     lower-case text> || ':' || <key> ), uuid v8. The ':space:' tag keeps it apart from every core_key_id (whose middle piece is a
--     uuid), so no caller's own key and no space key can name the same node;
--   * core_node_space_key(space, key, body) creates, or finds again, that node, and only when the caller is in the group by
--     core_in_group (a member at any depth, or a holder of a live change grant on it): anyone else is refused (42501) before the
--     database looks for the row, the same whether or not it exists (no oracle);
--   * a node it creates is the caller's (core_creator, as any create) and the group has change on it (one link, written by the
--     caller in the same statement), so every member may edit it and core_sum counts it as the group's. The maker's own change
--     link (node_owner's) is dropped in the same call: the maker edits only as a member, so leaving the group stops its edit
--     (found in security review).
--   * the derivation for anything outside the core: seedkeys.space_key_id.
SET ROLE core_owner;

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
DECLARE me uuid := public.core_caller(); k uuid; r uuid; a uuid;
BEGIN
  IF NOT public.core_in_group(me, space) THEN
    RAISE EXCEPTION 'only a member of the group writes a node in its key space' USING ERRCODE = '42501';
  END IF;
  SELECT f.node INTO a FROM public.fact f                    -- an alias in this key space answers first (fact_key_alias_once)
   WHERE f.source = 'core' AND f.body->>'op' = 'key.alias' AND coalesce(f.body->>'space', f.by::text) = space::text
     AND f.body ? 'space' AND f.body->>'key' = key;
  IF a IS NOT NULL THEN id := a; created := false; RETURN NEXT; RETURN; END IF;
  k := public.core_space_key_id(space, key);
  PERFORM set_config('core.key', jsonb_build_object('key', key, 'space', space)::text, true);
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  PERFORM set_config('core.key', '', true);
  IF r IS NOT NULL THEN
    INSERT INTO public.link (src, dst, kind) VALUES (space, k, 3);   -- the group has change; by = the caller, the creator
    PERFORM set_config('core.key_made', k::text, true);                 -- link_sweep: nothing to sweep for this one (27-filing.sql)
    DELETE FROM public.link l WHERE l.src = me AND l.dst = k AND l.kind = 3;   -- and the maker's own change goes: it edits
                                                                        -- through the group, so leaving the group stops it
    PERFORM set_config('core.key_made', '', true);
  END IF;
  id := k; created := r IS NOT NULL; RETURN NEXT;
END$$;

REVOKE EXECUTE ON FUNCTION core_space_key_id(uuid, text), core_node_space_key(uuid, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_space_key_id(uuid, text), core_node_space_key(uuid, text, text) TO core_app;
