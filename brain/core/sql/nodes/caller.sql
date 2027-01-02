-- Who is asking. Everything else begins here.
-- The API finds out who came, and says it once, first of all in a transaction. The database trusts the API for this, and for nothing else.
SET ROLE core_owner;

-- ---- The three Nodes that are the same in every Brain. Constants, so that an index and a wall may name them

-- * The Group «all». A Right given to it is a Right of everybody.
CREATE FUNCTION core_all_group() RETURNS uuid LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$ SELECT '00000000-0000-0000-0000-000000000001'::uuid $$;

-- * The Brain's own Account, for its own work. It sees nothing of others.
CREATE FUNCTION core_worker_account() RETURNS uuid LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$ SELECT '00000000-0000-0000-0000-000000000002'::uuid $$;

-- * The Account that goes to outside services. It stands in «all», so everybody sees who it is. It can never become a Keeper.
CREATE FUNCTION core_broker_account() RETURNS uuid LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$ SELECT '00000000-0000-0000-0000-000000000003'::uuid $$;

-- ---- What is said of who acts

CREATE TYPE core_acting AS (
  account    uuid,          -- who signs what is written
  through    text,          -- how they came: a word of core_ways
  at_group   uuid,          -- the Group they work in now
  until      timestamptz,   -- when their login or key ends
  fresh      boolean,       -- they signed in again just now
  only_look  boolean,       -- they may not write
  session    uuid,          -- the session of an agent
  automation jsonb,         -- the run that causes this
  tool       uuid,          -- the Tool that does it
  program    uuid,          -- the program that took the job
  acts_for   uuid,          -- the person somebody else stands in for
  by_grant   uuid,          -- the Grant that lets them
  site       uuid           -- the Site a guest looks at
);

-- Each way to come, one a line. account: whose it must be. must, may: what is said beside it; anything else is refused. looks: such a one writes nothing.
-- What each may do is decided in access/, not here (core_keys).
CREATE FUNCTION core_ways() RETURNS TABLE (through text, account text, must text[], may text[], looks boolean) LANGUAGE sql IMMUTABLE AS $$
  VALUES
    ('browser',    'any',    '{}'::text[],   '{at_group,until,fresh,only_look,tool,session}'::text[],   false), -- a person with a login
    ('confirm',    'any',    '{}',           '{at_group,until,fresh,only_look,tool}',                   false), -- the same, on the confirm page
    ('machine',    'any',    '{}',           '{at_group,until,only_look,tool,session}',                 false), -- a key made on the machine
    ('program',    'any',    '{acts_for}',   '{at_group,until,only_look,tool,session,by_grant}',        false), -- a program its person let in: its own Account
    ('job',        'any',    '{}',           '{at_group,tool,session,program,by_grant}',                false), -- the key of one job: the person it is done for
    ('automation', 'any',    '{automation}', '{at_group,tool,acts_for,by_grant}',                       false), -- a run
    ('connection', 'broker', '{}',           '{at_group,only_look,acts_for,by_grant}',                  false), -- the Broker
    ('worker',     'worker', '{}',           '{}',                                                      false), -- the Brain's own work
    ('signin',     'worker', '{}',           '{}',                                                      false), -- the API, before it knows who came
    ('nobody',     'none',   '{}',           '{only_look}',                                             true),  -- nobody signed in, and nobody will
    ('site',       'any',    '{site}',       '{}',                                                      true),  -- a guest of a Site: their Account, or the Node of a link
    ('installer',  'any',    '{}',           '{at_group,until,only_look}',                              true),  -- the key of an installer: who said yes to it
    ('asks',       'any',    '{}',           '{at_group,until}',                                        false), -- the API, to keep what somebody asks their person for: one Node Waiting
    ('tries',      'any',    '{}',           '{at_group,until}',                                        false), -- the API, for the look before an install: it writes, and nothing of it is ever kept
    ('agent',      'none',   '{}',           '{until,only_look}',                                       true),  -- the key the Brain's own agent waits with
    ('erase',      'any',    '{}',           '{}',                                                      false)  -- the Brain, on the day a person is erased: that person
$$;

-- * Said once for each write, first of all.
CREATE FUNCTION core_act_as(
  account uuid, through text, at_group uuid DEFAULT NULL, until timestamptz DEFAULT NULL, fresh boolean DEFAULT false, only_look boolean DEFAULT false,
  session uuid DEFAULT NULL, automation jsonb DEFAULT NULL, tool uuid DEFAULT NULL, program uuid DEFAULT NULL, acts_for uuid DEFAULT NULL, by_grant uuid DEFAULT NULL,
  site uuid DEFAULT NULL
) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  way  record;
  me   public.core_acting := ROW(account, through, at_group, until, coalesce(fresh, false), coalesce(only_look, false), session, automation, tool, program, acts_for, by_grant,
                              site);
BEGIN
  IF (public.core_said()).through IS NOT NULL THEN RAISE EXCEPTION 'who acts was said already' USING ERRCODE = '23514'; END IF;
  SELECT w.* INTO way FROM public.core_ways() w WHERE w.through = me.through;
  IF NOT FOUND THEN RAISE EXCEPTION 'no such way to come in' USING ERRCODE = '22023'; END IF;
  PERFORM public.core_check_said(me, way.account, way.must, way.may);
  PERFORM public.core_check_alive(me);

  PERFORM set_config('core.acting', jsonb_strip_nulls(to_jsonb(me))::text, true), set_config('core.caller', coalesce(me.account::text, ''), true);
  -- PostgreSQL itself refuses every write from here on, in every table and function (25006), and nothing in this transaction can take that back.
  IF me.only_look OR way.looks THEN PERFORM set_config('transaction_read_only', 'on', true); END IF;
  IF me.through = 'tries' THEN PERFORM public.core_mark('tried'); END IF;   -- it may write, and the end of the transaction is refused (marks.sql)
END$$;

-- * All that was said. `account` is who signs at this moment: where the Brain writes in another's name for a while, that one, and then nobody signed in again.
CREATE FUNCTION core_acting() RETURNS core_acting LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me public.core_acting := public.core_said(); signs uuid := nullif(current_setting('core.caller', true), '')::uuid;
BEGIN
  IF me.through IS NULL THEN RAISE EXCEPTION 'nobody said who acts' USING ERRCODE = 'VX007'; END IF;
  IF me.account IS DISTINCT FROM signs THEN me.account := signs; me.fresh := false; END IF;
  RETURN me;
END$$;

-- * What was said, word for word, whoever signs since; or a row of nothing.
CREATE FUNCTION core_said() RETURNS core_acting LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS
  $$
BEGIN RETURN jsonb_populate_record(NULL::public.core_acting, nullif(current_setting('core.acting', true), '')::jsonb); END$$;

-- * Who signs what is written now. Every new row takes it from here (tables/tables.sql). No SET: it is asked for each row, and names nothing but PostgreSQL's own.
CREATE FUNCTION core_caller() RETURNS uuid LANGUAGE plpgsql STABLE AS $$
DECLARE signs text := current_setting('core.caller', true);
BEGIN
  IF signs IS NULL OR signs = '' THEN RAISE EXCEPTION 'nobody is there to sign this' USING ERRCODE = 'VX007'; END IF;
  RETURN signs::uuid;
END$$;

-- * From here on this Account signs. Gives back who signed before: whoever calls it puts that back.
CREATE FUNCTION core_write_as(account uuid) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE before uuid := public.core_caller();
BEGIN
  IF account IS NULL THEN RAISE EXCEPTION 'nobody is there to sign this' USING ERRCODE = 'VX007'; END IF;
  PERFORM set_config('core.caller', account::text, true);
  RETURN before;
END$$;

-- ---- The parts of the doors above

-- Does what was said go together: the right Account, all that must be there, and nothing that may not.
CREATE FUNCTION core_check_said(me core_acting, whose text, must text[], may text[]) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  given text[] := ARRAY(SELECT s.key FROM jsonb_each(jsonb_strip_nulls(to_jsonb(me))) s WHERE s.key NOT IN ('account', 'through') AND s.value <> 'false'::jsonb);
  wrong text;
BEGIN
  wrong := CASE
    WHEN whose = 'none'   AND me.account IS NOT NULL                                        THEN 'account'
    WHEN whose = 'any'    AND me.account IS NULL                                            THEN 'account'
    WHEN whose = 'worker' AND me.account IS DISTINCT FROM public.core_worker_account()      THEN 'account'
    WHEN whose = 'broker' AND me.account IS DISTINCT FROM public.core_broker_account()      THEN 'account'
    WHEN NOT given @> must                                                                  THEN array_to_string(must, ', ')
    WHEN NOT given <@ (must || may)                                                         THEN (SELECT g FROM unnest(given) g WHERE g <> ALL (must || may) ORDER BY g LIMIT 1)
    -- a Grant is somebody's: who, must be said with it. For a job that is its Account
    WHEN me.by_grant IS NOT NULL AND me.acts_for IS NULL AND me.through <> 'job'            THEN 'acts_for'
    WHEN me.acts_for IS NOT NULL AND me.by_grant IS NULL AND me.through <> 'program'        THEN 'by_grant'
  END;
  IF wrong IS NOT NULL THEN RAISE EXCEPTION 'who acts was not said right: % and %', me.through, wrong USING ERRCODE = '22023'; END IF;
END$$;

-- Can they act at all: whoever acts, or is acted for, is there and has not ended; their login or key has not run out; what lets them act for a person is that
-- person's own; their job is still theirs.
CREATE FUNCTION core_check_alive(me core_acting) RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE has record;
BEGIN
  IF me.account = public.core_worker_account() THEN RETURN; END IF;   -- the Brain itself, also before its first Node is made
  IF me.until <= clock_timestamp()
     -- An erase begins by ending the Account, so that nothing else goes on. Only the erase passes, until it is done.
     OR EXISTS (SELECT 1 FROM unnest(ARRAY[me.account, me.acts_for, me.program]) who WHERE who IS NOT NULL
                   AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = who AND (n.ended IS NULL OR me.through = 'erase')))
     OR me.through = 'erase' AND public.core_erased(me.account)
     -- A Grant belongs to the person who is acted for, and a program is bound to them. At a job that person is the Account itself.
     OR me.by_grant IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.node g WHERE g.id = me.by_grant AND g.kind = 'Grant' AND g.ended IS NULL AND public.core_is_theirs(g.id, coalesce(me.acts_for, me.account)))
     OR me.through = 'program' AND public.core_with_its_person(me.account) IS DISTINCT FROM ARRAY[me.account, me.acts_for]
     OR me.program IS NOT NULL AND public.core_with_its_person(me.program) IS DISTINCT FROM ARRAY[me.program, me.account] THEN
    RAISE EXCEPTION 'they can act no more' USING ERRCODE = 'VX007';
  END IF;
  -- The key of a job says which session, and the session says how long it lives and for whom it was given. Without a session one may begin it. One that never had a
  -- job is only beginning: it reads the job and takes it. That it does nothing else access/rules.sql says (core_by_key).
  IF me.through = 'job' AND me.session IS NOT NULL THEN
    SELECT s.job_terms, s.first_job INTO has FROM public.session s WHERE s.id = me.session AND s.account = me.account;
    IF FOUND AND has.first_job IS NULL THEN RETURN; END IF;
    IF has.first_job IS NULL OR NOT public.core_job_is_taken(me.session) THEN RAISE EXCEPTION 'they can act no more' USING ERRCODE = 'VX007'; END IF;
    IF (has.job_terms->>'program')::uuid IS DISTINCT FROM me.program OR (has.job_terms->>'grant')::uuid IS DISTINCT FROM me.by_grant THEN
      RAISE EXCEPTION 'who acts was not said right: the job was taken otherwise' USING ERRCODE = '22023';
    END IF;
  END IF;
END$$;
