-- What can be set without a new version, all of it: every number, word and switch of the Brain that somebody may want otherwise. A Setting is a Fact on the Group or the
-- Account where it is set, for the whole Brain on «all»: so one sees who set it and when, and the newest holds. A limit is a Setting that says how much there may be at the most: past it the
-- Brain refuses. It holds for all that is in the Group, or for the one in it that the Fact names with `for`.
-- Nobody is asked here who they are: who may set one is asked in access/guard-facts.sql, and who may see them in its core_settings_seen.
-- One file, longer than most: a good half of it is the list of the Brain's own Settings, and the rest is how one is read, which is short only beside that list.
SET ROLE core_owner;

-- What one Setting is.
CREATE TYPE core_setting_form AS (
  key       text,
  type      text,      -- which values it takes: core_setting_fits
  usual     jsonb,     -- the value when nobody set one
  least     bigint,    -- of a number: from here
  most      bigint,    -- to here
  own_value boolean,   -- a Group may have its own, and its Keepers set it
  is_limit  boolean,   -- how much there may be at the most: of several the lowest holds. A Group may set one for somebody in it: an Account or a Group
  risks     text,      -- what a change of it may do: cost `money`; `opens` something to others, who comes in or what goes out; take a `wall` down;
                       -- what is kept goes sooner, `deletes`; or `none` of these
  says      text       -- what it means
);

-- ---- What others call

-- * The value that holds at a Group or an Account; at NULL, for the whole Brain: of a limit the lowest, of any other the nearest (core_setting_holds). At any other Node, that of the
-- Group it stands in. One that nobody there knows is refused, never NULL and never «no limit».
CREATE FUNCTION core_setting(key text, at uuid DEFAULT NULL) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE place uuid := public.core_setting_place(at); form public.core_setting_form := public.core_setting_of(key, place);
BEGIN
  RETURN (SELECT h.value FROM public.core_setting_holds(form, public.core_places_of(place)) h);
END$$;

-- * The same for a Setting that is a number. NULL: no limit.
CREATE FUNCTION core_number(key text, at uuid DEFAULT NULL) RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT (public.core_setting($1, $2) #>> '{}')::bigint $$;

-- * What is older than this has had its days. key: a Setting that says how many.
CREATE FUNCTION core_kept_since(key text) RETURNS timestamptz LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT now() - make_interval(days => public.core_number(key)::int) $$;

-- * All that are known there, or the one with this key: the Brain's own, and those of the Packages installed there or around it. `set_at`: on which Node its value was
-- set, `set_by` whom and `set_when`; NULL: the usual one holds. "least" stands in quotes, for bare it is a word of SQL that no column given back may have for its name.
CREATE FUNCTION core_settings(at uuid DEFAULT NULL, only_key text DEFAULT NULL)
RETURNS TABLE (key text, value jsonb, usual jsonb, type text, "least" bigint, most bigint, says text, own_value boolean, is_limit boolean, risks text,
               set_at uuid, set_by uuid, set_when timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE place uuid := public.core_setting_place(at); places uuid[] := public.core_places_of(place);
BEGIN
  RETURN QUERY
    SELECT f.key, h.value, f.usual, f.type, f.least, f.most, f.says, f.own_value, f.is_limit, f.risks, h.set_at, h.set_by, h.set_when
      FROM (SELECT l AS form FROM public.core_setting_list() l WHERE only_key IS NULL OR l.key = only_key UNION ALL SELECT b FROM public.core_settings_brought(place, only_key) b) every
      CROSS JOIN LATERAL (SELECT (every.form).*) f CROSS JOIN LATERAL public.core_setting_holds(every.form, places) h
     ORDER BY f.key;
END$$;

-- * Sets it. SQL NULL: this Node has no value of its own any more. The same value again writes nothing. whom: a limit for this one in the Group `at`, in the Fact the word `for`;
-- NULL: for all that is there. Whether it may stand there is asked last: whoever may set nothing there is not told which Settings a Package brought, nor who is in the Group.
CREATE FUNCTION core_set_setting(key text, value jsonb, at uuid DEFAULT NULL, whom uuid DEFAULT NULL) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE on_node uuid := coalesce(at, public.core_all_group());
BEGIN
  INSERT INTO public.fact (node, body, source)
    VALUES (on_node, jsonb_build_object('op', 'setting', 'key', key) || CASE WHEN value IS NULL THEN '{}' ELSE jsonb_build_object('value', value) END
                     || CASE WHEN whom IS NULL THEN '{}' ELSE jsonb_build_object('for', whom) END, 'setting');
  PERFORM public.core_setting_may_stand(public.core_setting_of(key, at), value, on_node, whom);
END$$;

-- The same again is not written. Looked at after the guard of access (c_setting) has asked who it is: they hear the same words whatever the value is.
CREATE FUNCTION core_same_setting() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE before public.fact := public.core_setting_on(public.core_setting_of(NEW.body->>'key', NEW.node), NEW.node, (NEW.body->>'for')::uuid);
BEGIN RETURN CASE WHEN before.body->'value' IS DISTINCT FROM NEW.body->'value' THEN NEW END; END$$;
CREATE TRIGGER d_same_setting BEFORE INSERT ON fact FOR EACH ROW WHEN (NEW.source = 'setting') EXECUTE FUNCTION core_same_setting();

-- May this value stand there; SQL NULL: may what stands there be taken back. For one Account or Group only a limit that is asked for it, and only in a Group it is in: else nothing would hold to it.
CREATE FUNCTION core_setting_may_stand(form core_setting_form, value jsonb, on_node uuid, whom uuid DEFAULT NULL) RETURNS void
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF whom IS NULL AND on_node <> public.core_all_group() AND NOT form.own_value THEN RAISE EXCEPTION '% is one for the whole Brain', form.key USING ERRCODE = '22023'; END IF;
  IF whom IS NOT NULL AND (form.is_limit AND (form.own_value OR public.core_is_account(whom)) AND public.core_setting_place(whom) = whom
                           AND on_node <> whom AND NOT public.core_is_account(on_node) AND on_node = ANY (public.core_limits_over(whom))) IS NOT TRUE THEN
    RAISE EXCEPTION '% is no limit for that one in this Group', form.key USING ERRCODE = '22023'; END IF;
  IF value IS NOT NULL AND public.core_setting_fits(form, value) IS NOT TRUE THEN RAISE EXCEPTION '% takes no such value', form.key USING ERRCODE = '22023'; END IF;
END$$;

-- ---- Which Settings there are

-- The Brain's own, in one list: key, type, the usual value, from, to, may a Group have its own, is it a limit, what a change risks, what it means.
-- NULL for from and to: whatever its type takes. A new one is a line here and nothing else. What must be known before the database answers, how long a request may take
-- for one, stands in api/server/start.py.
CREATE FUNCTION core_setting_list() RETURNS SETOF core_setting_form LANGUAGE sql IMMUTABLE AS $$
  VALUES
    -- The Brain
    ('own_hosts',                  'hosts',     '[]'::jsonb, NULL::bigint, NULL::bigint, false, false, 'wall',  'the host names this Brain itself answers at. No Package may declare one of them'),
    ('worker_on',                  'yes-no',    'true',      NULL,         NULL,         false, false, 'none',  'the Worker runs Automations'),
    -- How long things are kept. Always a number of days: nothing stays for ever because nobody set an end
    ('change_keep_days',           'days',      '2',         NULL,         NULL,         false, false, 'none',  'the news of a change'),
    ('asked_keep_days',            'days',      '1',         NULL,         NULL,         false, false, 'none',  'a question for a person''s yes, after it was answered or came too late'),
    ('answers_keep_days',          'days',      '2',         NULL,         NULL,         false, false, 'none',  'the answer to a write, for whoever sends it again'),
    ('events_keep_days',           'days',      '2',         NULL,         NULL,         false, false, 'none',  'an event that came from outside'),
    ('runs_keep_days',             'days',      '2',         NULL,         NULL,         false, false, 'none',  'a run that ended'),
    ('failed_runs_keep_days',      'days',      '365',       NULL,         NULL,         false, false, 'none',  'a failed run that an outside event started, while nobody ran it again or put it aside'),
    ('usage_keep_days',            'days',      '2',         NULL,         NULL,         false, false, 'none',  'a day''s count of what has a limit'),
    ('sessions_keep_days',         'days',      '30',        NULL,         NULL,         false, false, 'none',  'a session of an agent after it was last used, and how far a job got after nobody took it'),
    ('sessions_most',              'number',    '1000',      1,            NULL,         false, true,  'none',  'how many sessions one Account may have'),
    -- Signing in
    ('sign_in_services',           'names',     'null',      NULL,         NULL,         false, false, 'opens', 'which of the services described on the machine are on, in this order and under these names. None: all of them'),
    ('own_people',                 'addresses', '[]',        NULL,         NULL,         false, false, 'opens', 'this Brain''s own people'),
    ('own_domains',                'hosts',     '[]',        NULL,         NULL,         false, false, 'opens', 'the domains of their addresses. The service itself must say that the domain is theirs'),
    ('let_in',                     'text',      '"nobody"',  NULL,         NULL,         false, false, 'opens', 'who comes in beside them: nobody, invited or everybody. Any other word counts as nobody'),
    ('invited',                    'addresses', '[]',        NULL,         NULL,         false, false, 'opens', 'who comes in with invited, beside those an invitation or something shared waits for'),
    ('login_days',                 'days',      '30',        NULL,         90,           false, true,  'wall',  'how long a login lives without use'),
    ('login_longest_days',         'days',      '90',        NULL,         90,           false, true,  'wall',  'how long a login lives in all, and how long one that was ended is remembered'),
    ('sign_in_again',              'yes-no',    'true',      NULL,         NULL,         false, false, 'wall',  'one signs in again before one lets a program in, changes how one signs in, gives a key, or is erased, and before one acts as a Keeper of the Brain, or of a Group that asks for it. Off: nobody is asked, and whoever has a stolen login can do all of that'),
    ('signed_in_again_minutes',    'number',    '10',        1,            NULL,         false, true,  'wall',  'how long «signed in again just now» holds'),
    ('code_minutes',               'number',    '5',         1,            60,           false, true,  'wall',  'how long a code of another device may be used'),
    ('link_minutes',               'number',    '10',        1,            60,           false, true,  'wall',  'how long a link in a letter may be used'),
    ('sign_ins_a_minute',          'number',    '5',         1,            NULL,         false, true,  'wall',  'sign-ins for one address'),
    ('new_accounts_a_minute',      'number',    '30',        1,            NULL,         false, true,  'wall',  'new Accounts, in all'),
    ('codes_a_minute',             'number',    '20',        1,            NULL,         false, true,  'wall',  'codes from one place'),
    ('codes_in_all_a_minute',      'number',    '300',       1,            NULL,         false, true,  'wall',  'codes from everywhere together'),
    ('code_tries_a_minute',        'number',    '10',        1,            NULL,         false, true,  'wall',  'tries of a code for one person'),
    ('program_addresses',          'returns',   '["https://claude.ai/api/mcp/auth_callback", "https://www.cursor.com/agents/mcp/oauth/callback",
       "cursor://anysphere.cursor-mcp/oauth/callback", "https://chatgpt.com/connector_platform_oauth_redirect",
       "https://www.perplexity.ai/rest/connections/oauth_callback", "https://enterprise.perplexity.ai/rest/connections/oauth_callback"]',            NULL,         NULL,         false, false, 'wall',  'where the key of a program may go, beside the person''s own computer: whole addresses'),
    ('program_key_minutes',        'number',    '60',        1,            60,           false, true,  'wall',  'how long one key of a program lives'),
    ('program_unused_days',        'days',      '30',        NULL,         90,           false, true,  'wall',  'after so long without use a program is let in anew'),
    ('program_longest_days',       'days',      '90',        NULL,         90,           false, true,  'wall',  'and after so long in any case'),
    ('program_pages_a_minute',     'number',    '30',        1,            NULL,         false, true,  'wall',  'how often in a minute pages of programs are read at one host'),
    ('program_pages_in_all_a_minute', 'number', '300',       1,            NULL,         false, true,  'wall',  'and at all hosts together that no program here came from yet'),
    -- Groups and Rights
    ('keepers_sign_in_again',      'yes-no',    'false',     NULL,         NULL,         true,  false, 'wall',  'a Keeper signs in again before they act for the Group. For «all» it is always so'),
    ('first_keeper',               'id',        'null',      NULL,         NULL,         false, false, 'opens', 'which waiting Account keeps the Brain once somebody proves its address. It counts only while nobody keeps it'),
    ('share_outside',              'yes-no',    'true',      NULL,         NULL,         false, false, 'opens', 'a Right may go to an email address. When it cannot be read it is off'),
    ('scripts_for_others',         'yes-no',    'false',     NULL,         NULL,         false, false, 'wall',  'a page that somebody else made runs its script for whoever opens it. Off, one sentence stands there instead. When it cannot be read it is off'),
    ('scripts_for_guests',         'yes-no',    'true',      NULL,         NULL,         false, false, 'wall',  'the same for people who are only guests here, and for whoever opens a Site by its link. Off closes every Site to them at once. When it cannot be read it is off'),
    ('site_keys_a_minute',         'number',    '20',        1,            NULL,         false, true,  'wall',  'how many keys of links may be shown from one place in a minute, right or wrong'),
    ('site_asks_a_minute',         'number',    '120',       1,            NULL,         false, true,  'none',  'how often one who looks at a Site may ask it for something in a minute'),
    ('site_visit_hours',           'number',    '12',        1,            2160,         false, true,  'wall',  'how long after they opened a link to a Site somebody may look at it without opening it again'),
    ('invitation_days',            'days',      '7',         NULL,         NULL,         false, true,  'none',  'how long one side''s yes waits for the other''s'),
    ('invites_a_day',              'number',    '50',        NULL,         NULL,         false, true,  'opens', 'how many one Account may invite in a day'),
    ('asks_of_a_stranger',         'number',    '3',         0,            NULL,         false, true,  'opens', 'of how many things that one stranger shares somebody is asked at most, those they said no to counted. At 0 no guest asks anybody in, by an email address neither'),
    -- To 365: the Broker takes none that is longer (shared/contracts/broker)
    ('grant_days',                 'days',      '365',       NULL,         365,          false, true,  'wall',  'how long a Grant holds at most. A Package, and the Connection, may ask for fewer'),    -- as in shared/contracts/broker/broker.schema.json#grant_days/maximum
    -- Nodes, and how much one Account may write
    ('account_nodes',              'number',    'null',      NULL,         NULL,         false, true,  'none',  'Nodes of one Account. None: counted, and never refused'),
    ('account_writes_a_day',       'number',    'null',      NULL,         NULL,         false, true,  'none',  'operations of one Account in a day'),
    -- To 8 MiB: no request is larger (api/server/addresses.py)
    ('body_bytes',                 'number',    '8388608',   NULL,         8388608,      false, true,  'none',  'the largest text of a Node'),
    ('file_bytes',                 'number',    '8388608',   NULL,         8388608,      false, true,  'none',  'the largest file'),
    -- To 6 MiB: kept as text it is a third longer, and has to fit a Node
    ('picture_bytes',              'number',    '1048576',   1,            6291456,      false, true,  'none',  'the largest picture that is read from an address in the internet'),
    ('picture_seconds',            'number',    '10',        1,            20,           false, true,  'none',  'how long such an address may take to answer'),
    ('site_page_bytes',            'number',    '2097152',   1,            8388608,      false, true,  'none',  'the largest page of a site that is read for a job'),
    ('site_page_seconds',          'number',    '10',        1,            20,           false, true,  'none',  'how long such a page may take to answer'),
    -- Requests
    ('answer_bytes',               'number',    '16777216',  1,            134217728,    false, true,  'none',  'the most one answer carries'),
    ('tool_answer_bytes',          'number',    '40000',     1,            NULL,         false, true,  'none',  'the most an answer to an agent carries'),
    ('live_connections_most',      'number',    '2000',      1,            NULL,         false, true,  'none',  'open connections of agents, in one process'),
    ('live_connections_caller',    'number',    '20',        1,            NULL,         false, true,  'none',  'the same for one caller'),
    ('live_connection_seconds',    'number',    '600',       1,            NULL,         false, false, 'none',  'after so long such a connection is opened anew'),
    ('yes_days',                   'days',      '7',         NULL,         NULL,         false, true,  'none',  'how long what an agent asked for waits for a person''s yes'),
    -- Reading
    -- From 500: the Brain itself asks for pages of so many lines
    ('page_most',                  'number',    '1000',      500,          NULL,         false, true,  'none',  'the most lines of one page'),
    ('read_nodes_most',            'number',    '50',        1,            NULL,         false, true,  'none',  'the most Nodes that are read by one question'),
    ('links_look_most',            'number',    '5000',      1,            NULL,         false, true,  'none',  'how many links of one''s own are looked at for one page of them, and how many Nodes one step of a search along links may lead to'),
    ('links_into_look_most',       'number',    '20000',     0,            100000,       false, false, 'none',  'when no more links than this lead into a Node, they are read as they stand; when there are more, one''s own are gone through. With more, whoever has little waits longer for what strangers tied there'),
    ('find_look_most',             'number',    '1000',      1,            NULL,         false, true,  'none',  'how many Nodes a search looks at for one page'),
    ('find_sort_most',             'number',    '5000',      1,            NULL,         false, true,  'none',  'how many Nodes may be sorted or counted by one question'),
    ('ladder_count_most',          'number',    '50000',     1,            NULL,         false, true,  'none',  'how many Nodes a count by the steps of a ladder may count, and how many one step of its ways may lead to'),
    ('like_look_most',             'number',    '200',       1,            NULL,         false, true,  'none',  'how many Nodes are looked at for names that are like a new one'),
    ('like_from',                  'number',    '55',        1,            100,          false, false, 'none',  'from where on a name counts as like another: 100 is the very same, 0 has nothing of it'),
    ('count_steps_most',           'number',    '400',       1,            NULL,         false, true,  'none',  'the most steps of time in one count'),
    ('count_groups_most',          'number',    '50',        1,            NULL,         false, true,  'none',  'the most groups in each step of a count: all others are told as one more'),
    ('count_cells_most',           'number',    '2000',      1,            NULL,         false, true,  'none',  'the most groups in all the steps of a count'),
    -- Runs of Automations
    ('run_tries',                  'number',    '5',         1,            NULL,         false, false, 'none',  'how often a run is taken before it ends as failed'),
    ('runs_waiting_most',          'number',    '10000',     1,            NULL,         false, true,  'none',  'how many runs may wait at once'),
    ('runs_waiting_group_most',    'number',    '2000',      1,            NULL,         true,  true,  'none',  'how many of them may wait on account of one Group; of an Automation of «all», of one Account or Connection. What more it calls for is queued later'),
    ('clock_waits_most_seconds',   'number',    '60',        1,            NULL,         false, false, 'none',  'how long a run of the clock waits while events are done first. After that it goes before them'),
    ('run_seconds',                'number',    '3600',      1,            3600,         false, true,  'none',  'how long one run may take'),
    ('run_threads',                'number',    '8',         1,            100,          false, false, 'none',  'how many go at one time'),
    ('run_kept_bytes',             'number',    '1000000',   1,            NULL,         false, true,  'none',  'how much the Steps of one run may keep for the next ones'),
    ('automation_steps',           'number',    '20',        1,            NULL,         true,  true,  'none',  'Steps in one Automation'),
    ('automation_on_fail',         'number',    '3',         NULL,         NULL,         true,  true,  'none',  'Steps it has for a failure'),
    ('schedule_min_seconds',       'number',    '60',        1,            NULL,         false, false, 'none',  'the shortest time between two starts by the clock'),
    ('due_lead_seconds',           'number',    '2592000',   NULL,         NULL,         true,  true,  'none',  'how far ahead of a date in a Node the clock may start'),
    ('now_plus_days',              'number',    '366',       NULL,         366,          true,  true,  'none',  'how far from now now_plus may reach'),
    ('for_each_nodes',             'number',    '200',       1,            NULL,         true,  true,  'none',  'the most Nodes one start by the clock goes through'),
    ('linked_at_once',             'number',    '500',       1,            NULL,         true,  true,  'none',  'the most linked Nodes, or things of a list, that the Steps of one run go through'),
    ('mapping_items',              'number',    '1000',      1,            NULL,         true,  true,  'none',  'things one Mapping takes from one answer'),
    ('linked_nodes',               'number',    '5000',      1,            NULL,         true,  true,  'none',  'the most linked Nodes one sum reads'),
    ('request_pieces',             'number',    '50',        1,            NULL,         true,  true,  'none',  'pages of one answer'),
    ('request_retries',            'number',    '2',         NULL,         NULL,         false, false, 'none',  'how often a question to a service that failed is asked again'),
    ('ring_writes',                'number',    '2000',      1,            NULL,         true,  true,  'none',  'how many writes one chain of Automations may have, so that it does not go in a ring for ever'),
    ('ring_again',                 'number',    '20',        0,            NULL,         true,  true,  'none',  'how often one Step may come again in one chain'),
    ('chain_a_minute',             'number',    '100000',    1,            NULL,         false, true,  'none',  'how many runs may begin in a minute on account of one Account or Node, in one Group'),
    -- The work of agents
    ('agent_silent_minutes',       'number',    '60',        1,            NULL,         false, true,  'none',  'how long an agent may say nothing before its job waits again'),
    ('lasting_job_silent_minutes', 'number',    '5',         1,            NULL,         false, true,  'none',  'the same for a job that follows something'),
    ('job_longest_hours',          'number',    '24',        1,            24,           false, true,  'none',  'no job goes on longer'),
    ('models',                     'models',    '[]',        NULL,         NULL,         false, false, 'money', 'which models a person may choose for their agents, and what each costs, in US cents. By these prices a job is held to its limit of money'),
    ('decisions_think',            'yes-no',    'true',      NULL,         NULL,         false, false, 'money', 'a model that only chooses among given answers thinks a little before it does. No: not at all, which costs a tenth and may be wrong more often'),
    ('model_month_most_cents',     'number',    '100000',    1,            10000000,     false, false, 'money', 'the highest limit a month that a person may set for their model, in US cents'),     -- as in shared/contracts/broker/inference.schema.json#for_all/maximum
    ('paying_key',                 'id',        'null',      NULL,         NULL,         false, false, 'money', 'the Connection whose key pays for what Vexa''s agent does for everybody who has no key of their own. It is set where that key is connected. None: nobody pays for them'),
    ('paying_key_day_most_cents',  'number',    'null',      0,            NULL,         false, false, 'money', 'what that key may spend in a day for all together, in US cents. Once it is spent the jobs wait for the next day'),
    ('job_questions_most',         'number',    'null',      1,            NULL,         false, false, 'money', 'how many questions one job may ask of a model'),
    ('jobs_a_month_most',          'number',    'null',      1,            2000,         false, false, 'money', 'for how many jobs a month one person''s model may be asked. The Broker keeps a list of them, so it has an end'),
    ('jobs_at_once',               'number',    '4',         NULL,         NULL,         false, true,  'none',  'jobs for which a model is being asked at once, in all'),
    ('jobs_at_once_person',        'number',    '2',         NULL,         NULL,         false, true,  'none',  'the same for one person'),
    ('model_answer_minutes',       'number',    '10',        1,            NULL,         false, false, 'none',  'how long an answer of a model may take: so long a question counts, if its agent dies'),
    ('turn_kept_minutes',          'number',    '1',         NULL,         NULL,         false, false, 'none',  'how long a job keeps its turn after an answer, while its Tools work'),
    ('listening_asks_seconds',     'number',    '30',        5,            NULL,         false, false, 'money', 'how often at most a model is asked about what was just said, while an agent listens'),
    -- Outside services
    ('right_asked_every_seconds',  'number',    '15',        1,            NULL,         false, false, 'wall',  'how often it is asked again whether a stream or a wait may go on'),
    ('words_read_every_seconds',   'number',    '3',         1,            NULL,         false, false, 'none',  'how often the words of one live thing are read, for all who follow it together'),
    -- With more to read each waits longer, and nobody is refused. The service of our meetings takes 600 questions a minute from a whole Brain and 60 with the key of one
    -- person, those of the bots with them
    ('words_reads_a_minute',       'number',    '150',       1,            NULL,         false, false, 'none',  'readings of such words in a minute, by one process'),
    ('words_reads_a_minute_person', 'number',   '25',        1,            NULL,         false, false, 'none',  'the same with the key of one person'),
    ('streams_at_once',            'number',    '4',         1,            NULL,         false, true,  'none',  'streams open for one person'),
    ('files_at_once',              'number',    '2',         1,            NULL,         false, true,  'none',  'files being loaded for one person'),
    ('follow_at_once',             'number',    '4',         1,            NULL,         false, true,  'none',  'live things one person follows'),
    ('stream_longest_seconds',     'number',    '14400',     1,            NULL,         false, true,  'none',  'then the browser opens a stream anew'),
    ('connections_most',           'number',    '20',        0,            1000,         false, false, 'none',  'how many services one person may connect with a key of their own, and how many places they may have for events'),
    ('own_calls_a_minute',         'number',    '30',        1,            600,          false, false, 'none',  'how often one person''s own keys may be used in a minute, questions to their model with them'),
    ('own_calls_at_once_person',   'number',    '4',         1,            30,           false, false, 'none',  'how many of these calls go at once for one person. No fewer than jobs_at_once_person, or its jobs wait here'),
    ('own_calls_at_once',          'number',    '8',         1,            30,           false, false, 'none',  'the same for everybody together. No fewer than jobs_at_once'),
    ('hook_events_days',           'number',    '14',        1,            365,          false, false, 'none',  'how long the Broker keeps an event that a service sent'),
    ('drafts_an_hour',             'number',    '20',        1,            1000,         false, false, 'none',  'how many letters may be drafted in an hour in one mailbox'),
    ('connect_minutes',            'number',    '10',        1,            NULL,         false, true,  'none',  'how long a page that asks for a yes may stay open, and how long somebody may take at a service to sign in there or to let us in'),
    ('service_calls_a_second',     'number',    '20',        1,            1000,         false, false, 'none',  'how many calls go out to services in a second, for everybody together'),
    ('key_gone_minutes',           'number',    '2',         1,            NULL,         false, false, 'none',  'after so long a key the Broker cannot confirm counts as gone, and is said to be not confirmed'),
    -- Packages
    ('package_versions_kept',      'number',    '3',         NULL,         NULL,         false, false, 'none',  'how many versions of a Package stay whole at each Group, beside the one in force'),
    ('install_seconds',            'number',    '55',        10,           300,          false, false, 'none',  'how long an install may take. Past it nothing of it is written'),
    ('install_misfits_percent',    'number',    '10',        NULL,         100,          false, false, 'none',  'when more of the Nodes of one Kind than this do not fit its new form, an install stops for a look'),
    ('install_nodes_most',         'number',    '5000',      1,            NULL,         false, false, 'none',  'the most Nodes one Package brings'),
    ('install_links_most',         'number',    '200',       1,            NULL,         false, false, 'none',  'the most links of one of them, and the most Rights'),
    ('keepers_install',            'yes-no',    'true',      NULL,         NULL,         false, false, 'wall',  'the Keepers of a Group install Packages there, and take them out. Off: only the Keepers of the Brain do. When it cannot be read it is off'),
    -- Being erased
    ('erase_after_days',           'days',      '7',         7,            90,           false, true,  'none',  'how long after they asked a person is erased')
$$;

-- By its key: the Brain's own, else one of a Package in force there.
CREATE FUNCTION core_setting_of(key text, at uuid) RETURNS core_setting_form LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE form public.core_setting_form;
BEGIN
  SELECT l.* INTO form FROM public.core_setting_list() l WHERE l.key = core_setting_of.key;
  IF NOT FOUND THEN SELECT b.* INTO form FROM public.core_settings_brought(at, core_setting_of.key) b; END IF;
  IF form.key IS NULL THEN RAISE EXCEPTION 'there is no Setting %', key USING ERRCODE = '22023'; END IF;
  RETURN form;
END$$;

-- * A Setting as a Package says it. own: a Group may have its own, whatever the Package says.
CREATE FUNCTION core_setting_said(key text, said jsonb, own boolean DEFAULT false) RETURNS core_setting_form LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ROW($1, $2->>'type', $2->'usual', ($2->>'least')::bigint, ($2->>'most')::bigint, $3 OR coalesce($2->'own_value' = 'true', false), false,
             coalesce($2->>'risks', 'wall'), $2->>'says')::public.core_setting_form $$;

-- * Those of the Packages installed at this Group or around it: a Node {"kind": "Setting", "key", "type", "usual", "risks", "says", "least"?, "most"?, "own_value"?}
-- filed in the Package, where only an install files anything; so it goes with the Package. Its full key is `<package>.<key>`: it never takes one of the Brain's own. Of
-- two Packages of one name the nearest counts. One brought at a Group can be set there and in every Group inside: there is no «whole Brain» for it.
CREATE FUNCTION core_settings_brought(at uuid, only_key text DEFAULT NULL) RETURNS SETOF core_setting_form LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  RETURN QUERY
    SELECT DISTINCT ON (s.key) f.*
      FROM (SELECT up.place, up.nth, b.said, lower(p.body->>'name') || '.' || (b.said->>'key') AS key
              FROM unnest(public.core_places_of(at)) WITH ORDINALITY up(place, nth) JOIN public.core_installed() p ON p.at_group = up.place AND NOT p.gone
                   JOIN public.link f ON f.dst = p.id AND f.kind = 5 JOIN public.node n ON n.id = f.src AND n.kind = 'Setting' AND n.ended IS NULL
                   CROSS JOIN LATERAL (SELECT public.core_json(n.body) AS said) b) s
           CROSS JOIN LATERAL public.core_setting_said(s.key, s.said, s.place <> public.core_all_group()) f
     WHERE only_key IS NULL OR s.key = only_key
     ORDER BY s.key, s.nth;
END$$;

-- ---- What a value is, and which one holds

-- A model: how the service calls it, how people do, what it is for; how many tokens it reads, how many it may write with what it thinks before, and how much it thinks
-- (not at all is the Setting decisions_think); US cents for a million tokens in and out, and for one web search. A price with `over` holds for the whole question once
-- more than so many tokens go in. None is 0: by the price a job is held to its limit of money, so one that costs nothing would have no limit. The bounds are those of
-- inference.schema.json.
CREATE FUNCTION core_is_model(m jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN jsonb_typeof(m) = 'object' AND jsonb_typeof(m->'prices') = 'array' THEN
      m ?& '{id,name,says,window,answer,effort,prices,search}' AND m - '{id,name,says,window,answer,effort,prices,search}'::text[] = '{}'
      AND jsonb_typeof(m->'id') = 'string' AND m->>'id' ~ '^[a-z0-9][a-z0-9.-]{0,63}$'
      AND jsonb_typeof(m->'name') = 'string' AND length(m->>'name') BETWEEN 1 AND 60 AND jsonb_typeof(m->'says') = 'string' AND length(m->>'says') <= 200
      AND m->>'effort' IN ('low', 'medium', 'high', 'xhigh', 'max')
      AND public.core_whole_within(m->'window', 1000, 100000000)   -- as in shared/contracts/broker/inference.schema.json#tokens/maximum
      AND public.core_whole_within(m->'answer', 256, 8192)         -- as in shared/contracts/broker/inference.schema.json#max_tokens/maximum
      AND public.core_whole_within(m->'search', 1, 1000000)        -- as in shared/contracts/broker/inference.schema.json#cents/maximum
      AND jsonb_array_length(m->'prices') BETWEEN 1 AND 4
      AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(m->'prices') WITH ORDINALITY p(price, nth) WHERE CASE WHEN jsonb_typeof(p.price) = 'object' THEN
            p.price - '{in,out,over}'::text[] <> '{}' OR NOT public.core_whole_within(p.price->'in', 1, 1000000) OR NOT public.core_whole_within(p.price->'out', 1, 1000000)
            OR CASE WHEN p.nth = 1 THEN p.price ? 'over' ELSE NOT public.core_whole_within(p.price->'over', 1, 100000000) END ELSE true END)
    ELSE false END $$;

-- Is it a whole number from here to there. What is not there is none.
CREATE FUNCTION core_whole_within(v jsonb, lowest bigint, highest bigint) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN jsonb_typeof($1) = 'number' AND $1 #>> '{}' ~ '^[0-9]{1,15}$' THEN ($1 #>> '{}')::bigint BETWEEN $2 AND $3 ELSE false END $$;

-- A list of at most `most` texts, none longer than `longest`, that all look so.
CREATE FUNCTION core_all_like(v jsonb, most int, longest int, form text) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN jsonb_typeof(v) = 'array' THEN jsonb_array_length(v) <= most
    AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(v) x WHERE jsonb_typeof(x) <> 'string' OR length(x #>> '{}') > longest OR x #>> '{}' !~ form) ELSE false END $$;

-- * Is v a value of this Setting. JSON null is one only where «none» means something: no such Node, or a Setting that has no usual value; never for days.
-- The bounds: a text is a word or a short line; a host name has at most 253 characters and an address 320, by the rules of the internet; the addresses are read whole at
-- a sign-in, so for more than 1000 people one sets their domain.
-- `returns`: where a program is sent back to with its key; whose the usual ones are stands in api/signin/program/README.md. https, or a scheme of the program's own, such
-- as notes://. Never one that a browser itself runs or reads. And no star, for an address is compared whole.
CREATE FUNCTION core_setting_fits(form core_setting_form, v jsonb) RETURNS boolean LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  RETURN CASE
    WHEN v = 'null'::jsonb THEN form.type = 'id' OR (form.usual = 'null'::jsonb AND form.type <> 'days')
    ELSE CASE form.type
      WHEN 'yes-no'    THEN jsonb_typeof(v) = 'boolean'
      WHEN 'number'    THEN v #>> '{}' ~ '^[0-9]{1,15}$'       AND jsonb_typeof(v) = 'number' AND (v #>> '{}')::bigint BETWEEN coalesce(form.least, 0) AND coalesce(form.most, 999999999999999)
      WHEN 'days'      THEN v #>> '{}' ~ '^[1-9][0-9]{0,3}$'   AND jsonb_typeof(v) = 'number' AND (v #>> '{}')::bigint BETWEEN coalesce(form.least, 1) AND coalesce(form.most, 9999)
      WHEN 'text'      THEN jsonb_typeof(v) = 'string' AND length(v #>> '{}') <= 200
      WHEN 'id'        THEN jsonb_typeof(v) = 'string' AND v #>> '{}' ~ '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'
      WHEN 'hosts'     THEN public.core_all_like(v, 100, 253, '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$')
      WHEN 'addresses' THEN public.core_all_like(v, 1000, 320, '^[^@[:space:]]+@[^@[:space:]]+$')
      WHEN 'returns'   THEN public.core_all_like(v, 50, 512, '^(https://[a-z0-9][a-z0-9.-]*(:[0-9]{1,5})?/'
                              || '|(?!(https?|wss?|ftp|file|data|javascript|vbscript|blob|about|intent|view-source):)[a-z][a-z0-9+.-]{1,40}:/)[^[:space:]#*<>"\\]*$')
      WHEN 'models'    THEN CASE WHEN jsonb_typeof(v) = 'array' THEN jsonb_array_length(v) <= 16   -- an empty one: nobody may ask a model
                              AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(v) x WHERE public.core_is_model(x) IS NOT TRUE)
                              AND (SELECT count(DISTINCT x->>'id') FROM jsonb_array_elements(v) x) = jsonb_array_length(v) ELSE false END
      WHEN 'names'     THEN jsonb_typeof(v) = 'array' AND jsonb_array_length(v) <= 16 AND NOT EXISTS (   -- [{"id": a word, "name": what people read}]
                              SELECT 1 FROM jsonb_array_elements(v) x WHERE jsonb_typeof(x) <> 'object' OR x - 'id' - 'name' <> '{}'
                                 OR coalesce(x->>'id', '') !~ '^[a-z][a-z0-9_-]{0,31}$' OR length(coalesce(x->>'name', '')) NOT BETWEEN 1 AND 60)
      ELSE false END
    END;
END$$;

-- * The Fact that says it last on this very Node, for `whom` or for all there: its body has a `value`, or none when it was taken back. NULL: there is no such Fact. A value that does
-- not fit is passed over for the one before it. In plpgsql, which keeps its plan: it is asked for every Setting there is, on every Group upwards.
CREATE FUNCTION core_setting_on(form core_setting_form, on_node uuid, whom uuid DEFAULT NULL) RETURNS public.fact LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE said public.fact;
BEGIN
  SELECT f.* INTO said FROM public.fact f
   WHERE f.node = on_node AND f.source = 'setting' AND f.body->>'key' = form.key AND coalesce(f.body->>'for', '') = coalesce(whom::text, '')
     AND (NOT f.body ? 'value' OR public.core_setting_fits(form, f.body->'value'))
   ORDER BY f.id DESC LIMIT 1;
  RETURN said;
END$$;

-- Which value holds: always one. `places`: where one looks, the nearest first (core_places_of). Of a limit the lowest counts, «of several limits the lowest», and none is above every
-- number; of any other Setting the nearest. A limit in a Group is one for all there, or for somebody on the way to it. While «all» has none for all, the usual one is that, set by nobody.
CREATE FUNCTION core_setting_holds(form core_setting_form, places uuid[]) RETURNS TABLE (value jsonb, set_at uuid, set_by uuid, set_when timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE everybody constant uuid := public.core_all_group();
        way constant uuid[] := CASE WHEN form.is_limit THEN public.core_limits_over(places[1]) WHEN form.own_value THEN places ELSE ARRAY[everybody] END;
BEGIN
  RETURN QUERY
    WITH said AS MATERIALIZED (
      SELECT s.body->'value' AS value, up.place, s.by, s.at, up.nth, one.whom
        FROM unnest(way) WITH ORDINALITY up(place, nth)
             CROSS JOIN LATERAL (SELECT NULL::uuid UNION SELECT i FROM unnest(way[:up.nth - 1]) i WHERE form.is_limit) one(whom)
             CROSS JOIN LATERAL public.core_setting_on(form, up.place, one.whom) s
       WHERE s.body ? 'value')
    SELECT every.value, every.place, every.by, every.at
      FROM (SELECT * FROM said UNION ALL SELECT form.usual, NULL, NULL, NULL, NULL, NULL WHERE NOT EXISTS (SELECT 1 FROM said WHERE said.place = everybody AND said.whom IS NULL)) every
     ORDER BY CASE WHEN form.is_limit THEN (nullif(every.value, 'null') #>> '{}')::numeric END, every.nth LIMIT 1;
END$$;

-- Where a limit for this Group or Account may be set: at itself, and at every Group it stands in, outwards, «all» last. «What is set in a Group holds for all that stands in it»: an
-- Account stands in the Group of its own, whose Settings are said at the Account (core_setting_place), and a program in that of its person. So a Group somebody was let into sets no
-- limit for what they do elsewhere; what is counted for a Group is asked at that Group.
CREATE FUNCTION core_limits_over(at uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE everybody constant uuid := public.core_all_group();
BEGIN
  IF $1 = everybody THEN RETURN ARRAY[everybody]; END IF;
  RETURN $1 || ARRAY(SELECT coalesce(public.core_whose_group(w."group"), w."group") FROM public.core_groups_around(ARRAY[public.core_stands_in($1)]) w
                      WHERE w."group" <> everybody ORDER BY w.steps) || everybody;
END$$;
