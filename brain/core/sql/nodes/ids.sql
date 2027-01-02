-- How a Node gets its id, and how its text is read.
SET ROLE core_owner;

-- * A new id, in the order of time: 48 bits of milliseconds, the version, then chance (the layout of uuidv7). PostgreSQL 17 has no uuidv7(); this is the one
-- place where ids are made.
CREATE FUNCTION core_new_id() RETURNS uuid LANGUAGE sql VOLATILE AS $$
  SELECT overlay(replace(gen_random_uuid()::text, '-', '')
                 placing lpad(to_hex((extract(epoch FROM clock_timestamp()) * 1000)::bigint), 12, '0') || '7' from 1 for 13)::uuid
$$;

-- * The id that follows from a name. A name stands among the names of an Account or of a Group (`owner`); there one name always leads to one id, and nobody can
-- choose an id. So are made what the Brain names itself and what somebody names in their own names; what people name in a Group has a new id (names.sql). The formula is
-- fixed, for tools outside work out the same: the first 16 bytes of sha256(<namespace> ':' <owner, lower case> ':' <key>), as a uuid of version 8. The Nodes of a Group
-- made by an older Brain have ids of another formula: they are found by their names (names.sql), never by this.
CREATE FUNCTION core_id_of_key(owner uuid, key text) RETURNS uuid LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE h bytea;
BEGIN
  IF key IS NULL OR length(key) NOT BETWEEN 1 AND 200 THEN RAISE EXCEPTION 'a name is 1 to 200 characters' USING ERRCODE = '22023'; END IF;
  h := substring(sha256(convert_to('4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12:' || owner::text || ':' || key, 'UTF8')) from 1 for 16);
  h := set_byte(h, 6, (get_byte(h, 6) & 15) | 128);     -- version 8
  h := set_byte(h, 8, (get_byte(h, 8) & 63) | 128);     -- variant 10
  RETURN encode(h, 'hex')::uuid;
END$$;

-- * The text as JSON. NULL when it is no JSON object: a plain text is never parsed, for its first letter tells. No SET: node.kind is worked out by it at every write.
CREATE FUNCTION core_json(body text) RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN left(ltrim(body), 1) = '{' THEN CASE WHEN pg_input_is_valid(body, 'jsonb') THEN body::jsonb END END $$;

-- * A text as an id; NULL: it is none.
CREATE FUNCTION core_id_of_text(said text) RETURNS uuid LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$ SELECT CASE WHEN pg_input_is_valid($1, 'uuid') THEN $1::uuid END $$;
