-- core/sql/23-own-ids.sql · only you can create your own id; every other node id is minted by the core, or derived from the caller
-- and the caller's own key (schema step 12; the access hole found by an independent run, 21 Nov 2026).
--
-- The hole: any caller could create a node at any id, held change on it (rule 3), and with a member link inherited what that id
-- held. Created at a person's future identity id, it took that person over. The class closes at the root:
--   * core_app may no longer set node.id (INSERT on the body column only: the id is the column default, core_new_id());
--   * core_node_self(body) creates the caller's OWN person node, at the caller's id, which only that caller's token can be;
--   * core_node_key(key, body) creates, or finds again, the node at core_key_id(key): derived from the caller the core itself
--     established and the caller's key, so a key names a node only inside the caller's own space (a write key: a repeat writes
--     nothing twice and answers the existing node);
--   * any explicit other id from core_app meets the column privilege ("permission denied", 42501) before the database looks for
--     the row, so a hidden existing id and a free id are refused the same way (no oracle).
-- core_owner (install, bootstrap, fixtures loaded by the owner) keeps INSERT on id: it is not a caller path.
--
-- The derivation, exactly (for anything outside the core that names derived ids, e.g. the panel's adapter or the seeds loader):
--   core_key_id(key) = the first 16 bytes of sha256( '4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12' || ':' || <caller uuid, lower-case text>
--                      || ':' || <key> ), with the version nibble set to 8 and the variant bits to 10 (RFC 9562 "uuid v8").
--   core_key_id_of(owner, key) is the same with a named owner.
SET ROLE core_owner;

REVOKE INSERT (id) ON node FROM core_app;
GRANT INSERT (body) ON node TO core_app;

-- the one derivation, for a named owner (node_rec's stamp, the alias and find functions); core_key_id is the caller's case
CREATE FUNCTION core_key_id_of(owner uuid, key text) RETURNS uuid LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE h bytea;
BEGIN
  IF owner IS NULL THEN RAISE EXCEPTION 'an owner is a node id' USING ERRCODE = '22023'; END IF;
  IF key IS NULL OR length(key) = 0 OR length(key) > 200 THEN RAISE EXCEPTION 'a key is 1 to 200 characters' USING ERRCODE = '22023'; END IF;
  h := substring(sha256(convert_to('4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12:' || owner::text || ':' || key, 'UTF8')) from 1 for 16);
  h := set_byte(h, 6, (get_byte(h, 6) & 15) | 128);     -- version 8
  h := set_byte(h, 8, (get_byte(h, 8) & 63) | 128);     -- variant 10
  RETURN encode(h, 'hex')::uuid;
END$$;
CREATE FUNCTION core_key_id(key text) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS
  $$ SELECT public.core_key_id_of(public.core_caller(), key) $$;        -- definer, as core_node_key: core_key_id_of stays off core_app

CREATE FUNCTION core_node_self(body text) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller();
BEGIN
  INSERT INTO public.node (id, body) VALUES (me, body);
  RETURN me;
END$$;

-- a minted id the caller can learn: a plain INSERT with RETURNING cannot read back a node that has no change link yet (the walls)
CREATE FUNCTION core_node_new(body text) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n uuid := public.core_new_id();
BEGIN
  PERFORM public.core_caller();
  INSERT INTO public.node (id, body) VALUES (n, body);
  RETURN n;
END$$;

-- -> (id, created): created false when the caller's node at this key already exists (nothing written)
CREATE FUNCTION core_node_key(key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE tm boolean := current_setting('core.timing', true) = 'on'; t0 timestamptz := clock_timestamp();   -- step 97: its steps timed
        me uuid := public.core_caller(); k uuid := public.core_key_id(key); r uuid; a uuid;
BEGIN
  SELECT f.node INTO a FROM public.fact f                    -- an alias in the caller's own space answers first (fact_key_alias_once)
   WHERE f.source = 'core' AND f.body->>'op' = 'key.alias' AND coalesce(f.body->>'space', f.by::text) = me::text
     AND NOT f.body ? 'space' AND f.body->>'key' = key;
  IF tm THEN PERFORM public.core_timing_add('core_node_key.alias', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  IF a IS NOT NULL THEN id := a; created := false; RETURN NEXT; RETURN; END IF;
  PERFORM set_config('core.key', jsonb_build_object('key', key)::text, true);    -- node_rec checks it against the new id
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  IF tm THEN PERFORM public.core_timing_add('core_node_key.insert', extract(epoch FROM clock_timestamp() - t0) * 1000); END IF;
  PERFORM set_config('core.key', '', true);
  id := k; created := r IS NOT NULL; RETURN NEXT;
END$$;

REVOKE EXECUTE ON FUNCTION core_key_id_of(uuid, text), core_key_id(text), core_node_self(text), core_node_new(text), core_node_key(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_key_id(text), core_node_self(text), core_node_new(text), core_node_key(text, text) TO core_app;
