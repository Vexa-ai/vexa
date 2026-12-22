-- core/sql/02-ids.sql · who is calling, and the ids the core creates.
SET ROLE core_owner;

-- The caller: a setting on the transaction. The API sets it after it has checked who is calling:
--   SELECT set_config('core.caller', '<the caller's node id>', true);
-- The database trusts the application for this (A9 finding 5). Every write reads it; none takes a caller id as an argument.
-- Proven by: A6 (no caller: refused; a caller that is not an id: refused).
CREATE FUNCTION core_caller() RETURNS uuid LANGUAGE plpgsql STABLE AS $$
DECLARE v text := current_setting('core.caller', true);
BEGIN
  IF v IS NULL OR v = '' THEN RAISE EXCEPTION 'no caller set' USING ERRCODE = '42501'; END IF;
  RETURN v::uuid;
END$$;

-- Every id the core creates is a time-ordered uuid (the uuidv7 layout): 48 bits of milliseconds, the version, then random bits.
-- "Newest first by id" then works with no extra index. Postgres 16 has no uuidv7(); this is the one place ids are made.
-- A person's node id comes from outside (identity's account id) and may be any uuid.
-- Proven by: A10 (time-ordered uuid: at most 1.16 times bigint on any gated read, list or closure write).
CREATE FUNCTION core_new_id() RETURNS uuid LANGUAGE sql VOLATILE AS $$
  SELECT overlay(replace(gen_random_uuid()::text, '-', '')
                 placing lpad(to_hex((extract(epoch FROM clock_timestamp()) * 1000)::bigint), 12, '0') || '7' from 1 for 13)::uuid
$$;
GRANT EXECUTE ON FUNCTION core_caller(), core_new_id() TO core_app, core_rec;
