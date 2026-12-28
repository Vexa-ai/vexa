-- Who is calling. Everything else in this folder starts here.
SET ROLE core_owner;

-- The caller: a setting on the transaction. The API sets it after it has checked who is calling:
--   SELECT set_config('core.caller', '<the caller's node id>', true);
-- The database trusts the API for this. Every write reads it; none takes a caller id as an argument.
CREATE FUNCTION core_caller() RETURNS uuid LANGUAGE plpgsql STABLE AS $$
DECLARE v text := current_setting('core.caller', true);
BEGIN
  IF v IS NULL OR v = '' THEN RAISE EXCEPTION 'no caller set' USING ERRCODE = '42501'; END IF;
  RETURN v::uuid;
END$$;

-- "all": the one group everybody is in. Its id, in one place; a grant to it is a grant to everyone.
CREATE FUNCTION core_all() RETURNS uuid LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$ SELECT '00000000-0000-0000-0000-000000000001'::uuid $$;
GRANT EXECUTE ON FUNCTION core_all() TO core_app, core_rec;   -- a constant; the record's writers (core_rec) and invoker functions name it

-- ---- How the caller came in
-- Everything that is known about it, stated once for a transaction by whoever let it in: SELECT core_act('{"caller": …, "class": …}').
CREATE TYPE core_acting AS (
  caller   uuid,            -- who signs the writes
  class    text,            -- how they came in: plain, elevated, connector, open, task, automation
  acts_for uuid,            -- the person an automation or a connection stands in for
  grant_id uuid,            -- the permission it goes through
  until    timestamptz,     -- when a session with a time bound ends
  run      jsonb,           -- the automation run that causes it
  session  text,            -- the tool session it is part of
  broker   uuid             -- the identity of this deployment's connections
);

-- States it. The database trusts the API for what it says, as for the caller alone; a class or a field it does not know is refused. Each single
-- setting (core.caller, core.class, core.elevated, core.bounded, core.cause, core.session, core.broker) is written from it, so none is left
-- over from what was stated before.
CREATE FUNCTION core_act(said jsonb) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a public.core_acting; k text;
BEGIN
  SELECT x INTO k FROM jsonb_object_keys(said) x
   WHERE x <> ALL (ARRAY['caller', 'class', 'acts_for', 'grant_id', 'until', 'run', 'session', 'broker']) LIMIT 1;
  IF k IS NOT NULL THEN RAISE EXCEPTION 'not part of how a caller comes in: %', k USING ERRCODE = '22023'; END IF;
  a := jsonb_populate_record(NULL::public.core_acting, said);
  IF a.caller IS NULL THEN RAISE EXCEPTION 'no caller set' USING ERRCODE = '42501'; END IF;
  IF a.class IS NULL OR a.class <> ALL (ARRAY['automation', 'task', 'elevated', 'connector', 'open', 'plain']) THEN
    RAISE EXCEPTION 'not a class of session: %', a.class USING ERRCODE = '42501';
  END IF;
  IF (a.class = 'automation') <> (a.run IS NOT NULL) OR (a.class = 'task') <> (a.until IS NOT NULL) THEN
    RAISE EXCEPTION 'an automation names its run and a task its end, and no other class does' USING ERRCODE = '42501';
  END IF;
  PERFORM set_config('core.acting', said::text, true), set_config('core.caller', a.caller::text, true), set_config('core.class', a.class || ':' || a.caller, true),
          set_config('core.elevated', CASE WHEN a.class = 'elevated' THEN a.caller::text ELSE '' END, true), set_config('core.bounded', coalesce(a.until::text, ''), true),
          set_config('core.cause', coalesce(a.run::text, ''), true), set_config('core.session', coalesce(a.session, ''), true),
          set_config('core.broker', coalesce(a.broker::text, ''), true);
END$$;

-- What was stated; refused when nothing was. The caller is the one who signs at this moment: where the core writes in another's name for
-- a while, that one, and then no class.
CREATE FUNCTION core_context() RETURNS core_acting LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE a public.core_acting; me uuid := public.core_caller();
BEGIN
  a := jsonb_populate_record(NULL::public.core_acting, nullif(current_setting('core.acting', true), '')::jsonb);
  IF a.caller IS NULL THEN RAISE EXCEPTION 'nobody said how the caller came in' USING ERRCODE = '42501'; END IF;
  IF a.caller <> me THEN a.caller := me; a.class := NULL; END IF;
  RETURN a;
END$$;

GRANT EXECUTE ON FUNCTION core_act(jsonb), core_context() TO core_app;
GRANT EXECUTE ON FUNCTION core_caller() TO core_app, core_rec;
