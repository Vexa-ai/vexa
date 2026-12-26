-- How a record gets its id, and how a body and a name are read.
SET ROLE core_owner;

-- Every id the core makes is a time-ordered uuid (the uuidv7 layout): 48 bits of milliseconds, the version, then random bits. "Newest
-- first by id" then works with no extra index. PostgreSQL 17 has no uuidv7(); this is the one place ids are made.
CREATE FUNCTION core_new_id() RETURNS uuid LANGUAGE sql VOLATILE AS $$
  SELECT overlay(replace(gen_random_uuid()::text, '-', '')
                 placing lpad(to_hex((extract(epoch FROM clock_timestamp()) * 1000)::bigint), 12, '0') || '7' from 1 for 13)::uuid
$$;

-- ---- Ids derived from a key
-- A key names a node only inside a key space: the caller's own, or a group's. The id is a hash of the space and the key, so the same
-- key always finds the same node, and nobody can choose an id. The formula is fixed: tools outside the database derive the same ids.
--   own key     first 16 bytes of sha256(<namespace> ':' <owner uuid, lower case> ':' <key>), as a version 8 uuid
--   group key   the same over <namespace> ':space:' <group uuid> ':' <key>; the tag keeps the two apart
-- The one derivation, for a named owner; core_key_id above is the caller's own case.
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

-- The keeper of a place (packages/places.sql). No key in anybody's names leads to it.
CREATE FUNCTION core_keeper_id(place uuid) RETURNS uuid LANGUAGE plpgsql IMMUTABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
DECLARE h bytea := substring(sha256(convert_to('4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12:keeper:' || place::text, 'UTF8')) from 1 for 16);
BEGIN
  h := set_byte(h, 6, (get_byte(h, 6) & 15) | 128); h := set_byte(h, 8, (get_byte(h, 8) & 63) | 128);
  RETURN encode(h, 'hex')::uuid;
END$$;

-- ---- Reading a body
CREATE FUNCTION b2_json(t text) RETURNS jsonb LANGUAGE sql IMMUTABLE AS
$$ SELECT CASE WHEN left(ltrim(t), 1) = '{' THEN CASE WHEN pg_input_is_valid(t, 'jsonb') THEN t::jsonb END END $$;   -- cheap test first: a plain-text body is never parsed

-- A name compared without case, spaces, "-" or "_", so a look-alike does not pass for another name.
CREATE FUNCTION core_fold(s text) RETURNS text LANGUAGE sql IMMUTABLE AS $$ SELECT lower(regexp_replace(coalesce(s, ''), '[\s_-]', '', 'g')) $$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_key_id(text), core_fold(text) TO core_app;
GRANT EXECUTE ON FUNCTION core_new_id(), core_space_key_id(uuid, text) TO core_app, core_rec;
GRANT EXECUTE ON FUNCTION core_key_id_of(uuid, text) TO core_rec;
