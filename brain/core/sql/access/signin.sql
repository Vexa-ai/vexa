-- What may be used once: the state of a sign-in that came back from its provider, an OAuth code, the state of a connector's sign-in.
-- Nothing is kept while it is out: its start is sealed in the browser's own cookie. Only its use is a row, by the sha256 of its key,
-- until the moment it would have expired by itself; after that the row says nothing and the next use takes it away.
-- Only the operator (brain-api's own identity) writes it.
SET ROLE core_owner;

CREATE TABLE used_once (
  key  text PRIMARY KEY CHECK (key ~ '^[0-9a-f]{64}$'),   -- the sha256 of what was used: never the value itself
  ends timestamptz NOT NULL                             -- when it would have expired by itself
);
CREATE INDEX used_once_ends ON used_once (ends);
ALTER TABLE used_once ENABLE ROW LEVEL SECURITY;          -- no policy: only the owner's functions read it
ALTER TABLE used_once FORCE ROW LEVEL SECURITY;

-- true the first time `key` is used, false after. Each call takes away up to 100 rows whose end has passed; no row lives past the longest session (core_session_longest).
CREATE FUNCTION core_use_once(key text, ends timestamptz) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE made boolean;
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'what is used once is kept by the brain itself' USING ERRCODE = '42501';
  END IF;
  DELETE FROM public.used_once u WHERE u.key IN (
    SELECT o.key FROM public.used_once o WHERE o.ends < now() ORDER BY o.ends LIMIT 100 FOR UPDATE SKIP LOCKED);
  INSERT INTO public.used_once (key, ends)
  VALUES (core_use_once.key, least(greatest(core_use_once.ends, now()), now() + public.core_session_longest()))
  ON CONFLICT (key) DO NOTHING;
  GET DIAGNOSTICS made = ROW_COUNT;
  RETURN made;
END$$;

-- Whether `key` was used already, without using it: a page shown before its use says so.
CREATE FUNCTION core_used_once(key text) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'what is used once is kept by the brain itself' USING ERRCODE = '42501';
  END IF;
  RETURN EXISTS (SELECT 1 FROM public.used_once u WHERE u.key = core_used_once.key AND u.ends >= now());
END$$;

GRANT EXECUTE ON FUNCTION core_use_once(text, timestamptz), core_used_once(text) TO core_app;

-- The sessions that were ended before their time: a sign-out, a code-paired browser whose approver signed out, an OAuth grant revoked.
-- One row a session, by the session's own id, holding the end of that session's life; after that end the row says nothing (the session
-- is over by its own expiry) and the next ending takes it away. Every replica reads it by the key it already holds, never by a scan.
-- Only the operator (brain-api's own identity) writes and reads it.
SET ROLE core_owner;

CREATE TABLE session_end (
  session text PRIMARY KEY CHECK (length(session) BETWEEN 1 AND 200),   -- the session's id (s), or an OAuth grant's id
  ends    timestamptz NOT NULL                                          -- when that session would have ended by itself
);
CREATE INDEX session_end_ends ON session_end (ends);
ALTER TABLE session_end ENABLE ROW LEVEL SECURITY;                     -- no policy: only the owner's functions read it
ALTER TABLE session_end FORCE ROW LEVEL SECURITY;

-- The longest any session lives (an OAuth grant: 90 days); an end asked for beyond it is held to it, so no row outlives it.
CREATE FUNCTION core_session_longest() RETURNS interval LANGUAGE sql IMMUTABLE AS $$ SELECT interval '90 days' $$;

-- The session `session` is ended until `ends`. A row there already keeps the later of the two ends, so a second end never shortens the
-- first and a row whose end has passed is ended again. true when this call ended it, false when it was ended already. Each call also takes
-- away up to 100 rows whose end has passed: the table holds only sessions that would still be alive.
CREATE FUNCTION core_session_end(session text, ends timestamptz) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE was boolean;
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'sessions are ended by the brain itself' USING ERRCODE = '42501';
  END IF;
  DELETE FROM public.session_end e WHERE e.session IN (
    SELECT o.session FROM public.session_end o WHERE o.ends < now() ORDER BY o.ends LIMIT 100 FOR UPDATE SKIP LOCKED);
  SELECT e.ends >= now() INTO was FROM public.session_end e WHERE e.session = core_session_end.session;
  INSERT INTO public.session_end AS e (session, ends)
  VALUES (core_session_end.session, least(greatest(core_session_end.ends, now()), now() + public.core_session_longest()))
  ON CONFLICT (session) DO UPDATE SET ends = greatest(e.ends, excluded.ends);
  RETURN was IS NOT TRUE;
END$$;

-- Whether the session was ended before its time.
CREATE FUNCTION core_session_ended(session text) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'sessions are read by the brain itself' USING ERRCODE = '42501';
  END IF;
  RETURN EXISTS (SELECT 1 FROM public.session_end e WHERE e.session = core_session_ended.session AND e.ends >= now());
END$$;

GRANT EXECUTE ON FUNCTION core_session_end(text, timestamptz), core_session_ended(text) TO core_app;

-- The codes a person types to sign a new browser in (api/signin/pair.py): one row a code, by its keyed hash, from the moment something
-- is said of it (a sign-in it would add, or its approval) until the code's own end; then the row goes with the next code written.
-- A plain code is nothing here until a signed-in person approves it. Only the operator writes and reads it.
SET ROLE core_owner;

CREATE TABLE signin_code (
  code     text PRIMARY KEY CHECK (code ~ '^[0-9a-f]{64}$'),  -- the code's keyed hash: never the code
  adds     jsonb,                     -- the sign-in it adds to a person: {k, m, s: who it is, sealed}; none for a plain code
  approved jsonb,                     -- when, and the approver's session fields sealed (w): none until approved
  used     boolean NOT NULL DEFAULT false,
  ends     timestamptz NOT NULL,      -- the code's own end
  CHECK (adds IS NULL OR jsonb_typeof(adds) = 'object'), CHECK (approved IS NULL OR jsonb_typeof(approved) = 'object')
);
CREATE INDEX signin_code_ends ON signin_code (ends);
ALTER TABLE signin_code ENABLE ROW LEVEL SECURITY;              -- no policy: only the owner's functions read it
ALTER TABLE signin_code FORCE ROW LEVEL SECURITY;

-- Takes away up to 100 codes whose end has passed; called by each write of a code, after its own check of the caller.
CREATE FUNCTION core_code_keep() RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.signin_code c WHERE c.code IN (
    SELECT o.code FROM public.signin_code o WHERE o.ends < now() ORDER BY o.ends LIMIT 100 FOR UPDATE SKIP LOCKED);
END$$;

-- What is said of a code still alive: the sign-in it adds, its approval, whether it was used. No row: nothing.
CREATE FUNCTION core_code(code text) RETURNS TABLE (adds jsonb, approved jsonb, used boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'sign-in codes are the brain''s own' USING ERRCODE = '42501';
  END IF;
  RETURN QUERY SELECT c.adds, c.approved, c.used FROM public.signin_code c WHERE c.code = core_code.code AND c.ends >= now();
END$$;

-- The code adds a sign-in: said once, at its start. false when something was said of the code already.
CREATE FUNCTION core_code_adds(code text, adds jsonb, ends timestamptz) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE made boolean;
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'sign-in codes are the brain''s own' USING ERRCODE = '42501';
  END IF;
  PERFORM public.core_code_keep();
  INSERT INTO public.signin_code (code, adds, ends) VALUES (core_code_adds.code, core_code_adds.adds, least(core_code_adds.ends, now() + interval '1 hour'))
  ON CONFLICT (code) DO NOTHING;
  GET DIAGNOSTICS made = ROW_COUNT;
  RETURN made;
END$$;

-- The code is approved, once: -> (whether this call approved it, the sign-in it adds).
CREATE FUNCTION core_code_approve(code text, approved jsonb, ends timestamptz) RETURNS TABLE (done boolean, adds jsonb)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'sign-in codes are the brain''s own' USING ERRCODE = '42501';
  END IF;
  PERFORM public.core_code_keep();
  RETURN QUERY WITH w AS (
    INSERT INTO public.signin_code AS c (code, approved, ends)
    VALUES (core_code_approve.code, core_code_approve.approved, least(core_code_approve.ends, now() + interval '1 hour'))
    ON CONFLICT (code) DO UPDATE SET approved = EXCLUDED.approved WHERE c.approved IS NULL AND c.ends >= now()
    RETURNING c.adds)
  SELECT true, w.adds FROM w;
  IF NOT FOUND THEN RETURN QUERY SELECT false, NULL::jsonb; END IF;
END$$;

-- The approved code is used, once: true when this call used it.
CREATE FUNCTION core_code_use(code text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'sign-in codes are the brain''s own' USING ERRCODE = '42501';
  END IF;
  PERFORM public.core_code_keep();
  UPDATE public.signin_code c SET used = true WHERE c.code = core_code_use.code AND c.approved IS NOT NULL AND NOT c.used AND c.ends >= now();
  RETURN FOUND;
END$$;

GRANT EXECUTE ON FUNCTION core_code(text), core_code_adds(text, jsonb, timestamptz), core_code_approve(text, jsonb, timestamptz),
  core_code_use(text) TO core_app;
