-- How somebody gets in: their ways in, and what a sign-in must remember. All of it stands in one table, pass, each row under a hash the API made.
--
--   what the row says     what it is                                              when it goes
--   nothing               a login or a key that was ended, a text used once       when it would have run out by itself
--   code                  a code of another device                                within the hour
--   way                   a way in: who somebody is at one service                when it is taken away, or with its Account
--   address               an address, and whose it is (addresses.sql)             with its Account, or when nothing waits there any more
--   program               what a program was let do (programs.sql)                with its Account, when it is let in no more
--
-- A login that lives is written down nowhere: it is closed into its cookie.
-- One file, longer than most: all of these are rows of one table, and each must know when the others go.
SET ROLE core_owner;

-- ---- Ways in

-- * Who is behind this way in. In a Brain brought from an older one nothing is written down about some, but the id of an Account follows from them: that id is `before`, and it counts
-- while no way leads to that Account. No row: nobody yet.
CREATE FUNCTION core_account_behind(key text, before uuid) RETURNS TABLE (account uuid, way jsonb, ended boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('signin');
  RETURN QUERY SELECT p.account, p.said->'way', n.ended IS NOT NULL FROM public.pass p JOIN public.node n ON n.id = p.account WHERE p.key = core_account_behind.key AND p.said ? 'way';
  IF NOT FOUND THEN
    RETURN QUERY SELECT n.id, NULL::jsonb, n.ended IS NOT NULL FROM public.node n WHERE n.id = core_account_behind.before AND NOT public.core_has_way(n.id);
  END IF;
END$$;

-- * An Account for who came by this way, what each Account starts with, and the way itself. Asked at every sign-in: a second time it makes only what is missing, and keeps the way as it
-- is now. An Account that has ended is not opened again: whoever comes back after that is somebody new.
CREATE FUNCTION core_make_person(key text, way jsonb, before uuid) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE one uuid; signed uuid; by_itself boolean; brought constant boolean := (way->'brought') = 'true';
BEGIN
  PERFORM public.core_must_be('signin');
  PERFORM public.core_check_hash(key), public.core_check_way(way);
  PERFORM public.core_hold_pass(key);                                               -- two sign-ins at once: the second finds what the first made
  one := public.core_who_has(key);
  IF one IS NULL AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = before AND n.ended IS NULL) AND NOT public.core_has_way(before) THEN
    IF NOT public.core_is_person(before) THEN RAISE EXCEPTION 'this id is no person''s' USING ERRCODE = '22023'; END IF;
    one := before;
  END IF;

  IF one IS NULL THEN
    by_itself := public.core_begin_by_itself();
    one := CASE WHEN before IS NULL OR public.core_is_node(before) THEN public.core_new_id() ELSE before END;
    signed := public.core_write_as(one);
    INSERT INTO public.node (id, body) VALUES (one, '{"kind": "User"}');
    PERFORM public.core_write_as(signed), public.core_end_by_itself(by_itself);
  END IF;
  -- Once, when they come as one of us for the first time: what was taken from them in «all» is not given back by a sign-in.
  PERFORM public.core_make_own_group(one, one_of_us => NOT brought AND NOT EXISTS (SELECT 1 FROM public.pass p WHERE p.account = one AND p.said->'way'->'brought' = 'false'));
  PERFORM public.core_keep_way(key, one, way);
  RETURN one;
END$$;

-- * What each Account starts with, a second time only what is missing. The closed Group it has for itself, in which it stands and which it keeps: for a person in «all», for an agent in
-- the one of its person, who keeps it too. one_of_us: let in by a list or a domain, now or later, a person sees in «all»; whoever came by an invitation has no Right there, and is a guest.
-- What an agent may there its person says (programs.sql).
CREATE FUNCTION core_make_own_group(one uuid, one_of_us boolean DEFAULT false) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE by_itself constant boolean := public.core_begin_by_itself(); signed constant uuid := public.core_write_as(one); own uuid; made boolean;
        person constant uuid := (SELECT n.owner FROM public.node n WHERE n.id = one AND n.kind = 'Program');
BEGIN
  own := public.core_id_at('account-group:' || one, one);
  made := (SELECT m.created FROM public.core_make_as(own, '{"kind": "Group", "name": "Account"}', 'account-group:' || one, NULL, coalesce(public.core_group_of_their_own(person), public.core_all_group()), true) m);
  IF made THEN
    UPDATE public.node n SET stands = own WHERE n.id = one;
    INSERT INTO public.link (src, dst, kind) SELECT who, own, 4 FROM unnest(ARRAY[one, person]) who WHERE who IS NOT NULL ON CONFLICT DO NOTHING;
  END IF;
  INSERT INTO public.link (src, dst, kind) SELECT n.id, public.core_all_group(), 2 FROM public.node n
   WHERE one_of_us AND n.id = one AND public.core_kind_of_person(n.kind) ON CONFLICT DO NOTHING;
  PERFORM public.core_write_as(signed), public.core_end_by_itself(by_itself);
END$$;

-- * Every way in of this Account; with a program, only the one it was let in by. For the API, the person themselves, and a Keeper of the Brain. No row: it has ended.
CREATE FUNCTION core_ways_in(account uuid, program uuid) RETURNS TABLE (key text, way jsonb, since timestamptz) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_comes_by('signin') <> 'yes' THEN PERFORM public.core_own_or_brain_keeper(account); END IF;
  RETURN QUERY
    SELECT p.key, p.said->'way', (p.said->>'since')::timestamptz FROM public.pass p JOIN public.node n ON n.id = p.account AND n.ended IS NULL
     WHERE p.account = core_ways_in.account AND p.said ? 'way'
       AND (program IS NULL OR EXISTS (SELECT 1 FROM public.node g WHERE g.id = program AND g.kind = 'Program' AND public.core_is_theirs(g.id, p.account) AND g.ended IS NULL
                                                                     AND public.core_program_let(g.id)->>'way' = p.key))
     ORDER BY 3, 1;
END$$;

-- * One more way in, for the caller themselves, signed in again: whoever has it can come back by it for ever.
CREATE FUNCTION core_add_signin(key text, way jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := (public.core_acting()).account; behind uuid;
BEGIN
  PERFORM public.core_own_or_brain_keeper(me), public.core_check_hash(key), public.core_check_way(way);
  PERFORM public.core_sign_in_first('add_signin');
  PERFORM public.core_hold_pass(key);
  IF EXISTS (SELECT 1 FROM public.pass p WHERE p.account = me AND p.said ? 'way' AND p.said->'way'->'kind' <> way->'kind') THEN
    RAISE EXCEPTION 'this way in is of another kind than theirs' USING ERRCODE = '23514', DETAIL = 'another_kind'; END IF;
  behind := public.core_who_has(key);
  IF behind <> me THEN RAISE EXCEPTION 'somebody signs in by this already' USING ERRCODE = '23505'; END IF;
  PERFORM public.core_keep_way(key, me, way);
  IF behind IS NULL THEN PERFORM public.core_note(me, jsonb_build_object('did', 'signin_added', 'service', way->'service')); END IF;
END$$;

-- * One way in less, and with it every program that was let in by it. The last one stays: without it nobody could come in as this person any more.
CREATE FUNCTION core_end_signin(account uuid, key text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE one constant uuid := account; hash constant text := key; service jsonb; program uuid;
BEGIN
  PERFORM public.core_own_or_brain_keeper(one), public.core_sign_in_first('add_signin');
  PERFORM 1 FROM public.node n WHERE n.id = one AND n.ended IS NULL FOR NO KEY UPDATE;             -- two at once: one of the two ways stays
  service := (SELECT p.said->'way'->'service' FROM public.pass p WHERE p.key = hash AND p.account = one AND p.said ? 'way');
  IF service IS NULL THEN PERFORM public.core_refuse(NULL); END IF;
  IF NOT EXISTS (SELECT 1 FROM public.pass p WHERE p.account = one AND p.said ? 'way' AND p.key <> hash) THEN
    RAISE EXCEPTION 'it is the last way in' USING ERRCODE = '23514', DETAIL = 'last_way'; END IF;
  DELETE FROM public.pass p WHERE p.key = hash;
  FOR program IN SELECT g.id FROM public.node g WHERE g.owner = one AND g.kind = 'Program' AND g.ended IS NULL AND public.core_program_let(g.id)->>'way' = hash ORDER BY 1 LOOP
    PERFORM public.core_account_over(program, 'way_ended');
  END LOOP;
  PERFORM public.core_note(one, jsonb_build_object('did', 'signin_ended', 'service', service));
END$$;

-- * Refuses, unless it is the caller themselves, on a page, or a Keeper of the Brain. Others hear the same whether the Account is there or not.
CREATE FUNCTION core_own_or_brain_keeper(account uuid) RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE why text := public.core_themselves(account);
BEGIN
  IF why <> 'yes' THEN why := public.core_may('decide', public.core_all_group()); END IF;
  PERFORM public.core_refuse(why);
END$$;

-- * Refuses while the caller has not signed in again just now. act: what for; each is one that a stolen login could do for good.
CREATE FUNCTION core_sign_in_first(act text) RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF (act IN ('erase_me', 'add_signin', 'put_key', 'let_program_in')) IS NOT TRUE THEN RAISE EXCEPTION 'no such act: %', act USING ERRCODE = '22023'; END IF;
  PERFORM public.core_refuse(public.core_signed_in_now());
END$$;

-- Does a way in lead to this Account, or did one before it ended.
CREATE FUNCTION core_has_way(account uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.pass p WHERE p.account = $1 AND p.said ? 'way') $$;

-- Whose way in or address this is. NULL: nobody's, or of an Account that has ended.
CREATE FUNCTION core_who_has(key text) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT p.account FROM public.pass p JOIN public.node n ON n.id = p.account AND n.ended IS NULL WHERE p.key = $1 AND (p.said ? 'way' OR p.said ? 'address') $$;

-- Keeps it as it is now. Since when it leads to this Account stays.
CREATE FUNCTION core_keep_way(key text, account uuid, way jsonb) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.pass AS p (key, account, until, said) VALUES ($1, $2, 'infinity', jsonb_build_object('way', $3, 'since', now()))
  ON CONFLICT ON CONSTRAINT pass_pkey DO UPDATE SET account = excluded.account, until = excluded.until,
    said = excluded.said || CASE WHEN p.account = excluded.account AND p.said ? 'since' THEN jsonb_build_object('since', p.said->'since') ELSE '{}' END $$;

-- Exactly what api/signin says of a way in, and nothing else.
CREATE FUNCTION core_check_way(way jsonb) RETURNS void LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE good boolean := false;
BEGIN
  IF jsonb_typeof(way) = 'object' THEN
    good := length(way::text) <= 4000 AND way ?& '{kind,service,issuer,subject,address,domain,brought}' AND way - '{kind,service,issuer,subject,address,domain,brought}'::text[] = '{}'
        AND way->>'kind' IN ('ours', 'open') AND jsonb_typeof(way->'brought') = 'boolean' AND jsonb_typeof(way->'domain') IN ('string', 'null')
        AND NOT EXISTS (SELECT 1 FROM unnest('{service,issuer,subject,address}'::text[]) f WHERE jsonb_typeof(way->f) <> 'string' OR way->>f = '');
  END IF;
  IF good IS NOT TRUE THEN
    RAISE EXCEPTION 'a way in says its kind, service, issuer, subject, address and domain, and whether something brought them' USING ERRCODE = '22023'; END IF;
END$$;

-- ---- Used once, and ended before its time

-- * Yes the first time, no after that. It stands in the write of whatever it lets happen, so whoever does that asks it: a page that was pressed, a link, an answer of
-- a service, a renewal.
CREATE FUNCTION core_use_once(key text, until timestamptz) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_uses_once(), public.core_check_hash(key);
  IF until IS NULL OR until > public.core_longest_kept() THEN RAISE EXCEPTION 'something used once is remembered for 90 days at the most' USING ERRCODE = '22023'; END IF;
  INSERT INTO public.pass (key, until) VALUES (core_use_once.key, core_use_once.until) ON CONFLICT DO NOTHING;
  RETURN FOUND;
END$$;

-- * Was it used, without using it.
CREATE FUNCTION core_was_used(key text) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_uses_once();
  RETURN public.core_is_over(key);
END$$;

-- * A login or a key is over from now on. Remembered until it would have run out by itself, of two ends until the later one, and for 90 days at the most: nothing lives longer.
CREATE FUNCTION core_end_login(key text, until timestamptz) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('signin'), public.core_check_hash(key);
  IF until IS NULL THEN RAISE EXCEPTION 'until when would it have lived' USING ERRCODE = '22023'; END IF;
  INSERT INTO public.pass AS p (key, until) VALUES (core_end_login.key, least(core_end_login.until, public.core_longest_kept()))
  ON CONFLICT ON CONSTRAINT pass_pkey DO UPDATE SET until = greatest(p.until, excluded.until);
END$$;

-- * Is this login or key over: it was ended, or whoever it is of acts no more. A program acts no more once its person does not.
CREATE FUNCTION core_login_ended(key text, account uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('signin');
  RETURN public.core_is_over(key)
      OR NOT EXISTS (SELECT 1 FROM public.node n JOIN public.node o ON o.id = CASE n.kind WHEN 'Program' THEN n.owner ELSE n.id END
                      WHERE n.id = core_login_ended.account AND n.ended IS NULL AND o.ended IS NULL AND NOT public.core_erased(o.id));
END$$;

CREATE FUNCTION core_is_over(key text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.pass p WHERE p.key = $1 AND p.said IS NULL AND p.until > now()) $$;

-- ---- The code of another device
-- In its row: code {"said": what the API keeps beside it, "approved", "used"}.

-- * Keeps a new one, for as long as the Setting `code_minutes` says at the most. No: this very code is out already.
CREATE FUNCTION core_save_code(key text, until timestamptz, said jsonb) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('signin'), public.core_check_hash(key);
  IF until IS NULL OR jsonb_typeof(said) IS DISTINCT FROM 'object'
     OR until > now() + make_interval(mins => public.core_number('code_minutes')::int + 1) THEN      -- a minute more, for two clocks that differ
    RAISE EXCEPTION 'a code holds as long as the Setting code_minutes says at the most, and what is kept beside it is an object' USING ERRCODE = '22023'; END IF;
  INSERT INTO public.pass AS p (key, until, said)
    VALUES (core_save_code.key, core_save_code.until, jsonb_build_object('code', jsonb_build_object('said', core_save_code.said, 'approved', false, 'used', false)))
  ON CONFLICT ON CONSTRAINT pass_pkey DO UPDATE SET account = NULL, until = excluded.until, said = excluded.said WHERE p.until <= now() AND p.said ? 'code';
  RETURN FOUND;
END$$;

-- * How it stands. No row: it is over, or never was.
CREATE FUNCTION core_look_at_code(key text) RETURNS TABLE (said jsonb, approved boolean, used boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('signin');
  RETURN QUERY SELECT p.said->'code'->'said', (p.said->'code'->>'approved')::boolean, (p.said->'code'->>'used')::boolean
                 FROM public.pass p WHERE p.key = core_look_at_code.key AND p.said ? 'code' AND p.until > now();
END$$;

-- * This person says yes to it, once. said: what the API closes into the yes. The code goes with their Account.
CREATE FUNCTION core_approve_code(key text, account uuid, said jsonb DEFAULT NULL) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('signin');
  IF public.core_is_person(account) IS NOT TRUE THEN RAISE EXCEPTION 'only a person says yes to a code' USING ERRCODE = '22023'; END IF;
  UPDATE public.pass p SET account = core_approve_code.account,
         said = jsonb_build_object('code', jsonb_build_object('said', (p.said->'code'->'said') || coalesce(core_approve_code.said, '{}'), 'approved', true, 'used', false))
   WHERE p.key = core_approve_code.key AND p.said->'code'->'approved' = 'false' AND p.until > now();
  RETURN FOUND;
END$$;

-- * Uses it, once: as whom the other device comes in. No row: nobody said yes, it was used, or it is over.
CREATE FUNCTION core_use_code(key text) RETURNS TABLE (account uuid, said jsonb) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('signin');
  RETURN QUERY UPDATE public.pass p SET said = jsonb_set(p.said, '{code,used}', 'true')
                WHERE p.key = core_use_code.key AND p.said->'code'->'approved' = 'true' AND p.said->'code'->'used' = 'false' AND p.until > now() AND public.core_is_person(p.account)
            RETURNING p.account, p.said->'code'->'said';
END$$;

-- ---- What a sign-in writes down about somebody

-- * A Fact on their Account, in the words below and no others.
CREATE FUNCTION core_note_login(account uuid, what jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('signin');
  IF what->>'did' = 'key_made' AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = account AND n.kind = 'Identity') THEN      -- it would be one to all they may do, in nobody's hands
    RAISE EXCEPTION 'no key is made for what a Package acts as' USING ERRCODE = '23514'; END IF;
  IF what->>'did' = 'address_proved' AND public.core_who_has(public.core_address_key(what->>'address')) <> account THEN
    RAISE EXCEPTION 'this address is not theirs' USING ERRCODE = '23514'; END IF;
  RETURN public.core_note(account, what);
END$$;

-- Each word, and what stands beside it. shared/contracts/fact says the same.
CREATE FUNCTION core_signin_words() RETURNS TABLE (did text, beside text[]) LANGUAGE sql IMMUTABLE AS $$
  VALUES
    ('address_proved', '{service,address}'::text[]),
    ('came_from',      '{page}'),
    ('signin_added',   '{service}'),
    ('signin_ended',   '{service}'),
    ('code_approved',  '{until}'),
    ('link_made',      '{until}'),
    ('program_let_in', '{program,name,home}'),
    ('key_made',       '{key,kind,for,until}'),
    ('key_taken_back', '{key}'),
    ('not_erased',     '{why}')
$$;

-- The same, for the functions of the Brain: whoever calls it has asked who is calling.
CREATE FUNCTION core_note(account uuid, what jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE good boolean := false; said bigint;
BEGIN
  IF jsonb_typeof(what) = 'object' AND public.core_is_account(account) THEN
    good := EXISTS (SELECT 1 FROM public.core_signin_words() w WHERE w.did = what->>'did' AND what ?& w.beside AND what - w.beside - 'did' = '{}')
        AND NOT EXISTS (SELECT 1 FROM jsonb_each(what) f WHERE jsonb_typeof(f.value) <> 'string' OR length(f.value #>> '{}') NOT BETWEEN 1 AND 400
                           OR CASE WHEN f.key = 'until' THEN NOT pg_input_is_valid(f.value #>> '{}', 'timestamptz')
                                   WHEN f.key IN ('key', 'for', 'program') THEN NOT pg_input_is_valid(f.value #>> '{}', 'uuid')
                                   WHEN f.key = 'page' THEN f.value #>> '{}' !~ '^[a-z0-9-]{1,40}$' ELSE false END);
  END IF;
  IF good IS NOT TRUE THEN RAISE EXCEPTION 'a sign-in says no such thing' USING ERRCODE = '22023'; END IF;
  INSERT INTO public.fact (node, body, source) VALUES (account, what, 'signin') RETURNING id INTO said;
  RETURN said;
END$$;

-- ---- What the functions above ask

-- Whoever uses something once comes by one of these ways, or is refused: what it lets happen is written in the same write, so it is asked by whoever writes that.
CREATE FUNCTION core_uses_once() RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN PERFORM public.core_refuse(public.core_comes_by('browser', 'confirm', 'machine', 'signin', 'connection')); END$$;

CREATE FUNCTION core_check_hash(key text) RETURNS void LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF key IS NULL OR key !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION 'it is named by its hash, never by itself' USING ERRCODE = '22023'; END IF;
END$$;

-- Nobody else changes what is under this hash until this write is over, also while there is no row yet.
CREATE FUNCTION core_hold_pass(key text) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT pg_advisory_xact_lock(hashtextextended('pass:' || $1, 0)) $$;

-- * No login, key or signature lives longer than LONGEST of core/api/signin/login.py, whatever a Setting says, so none has to be remembered longer. A day more, for two clocks that differ.
CREATE FUNCTION core_longest_kept() RETURNS timestamptz LANGUAGE sql STABLE AS $$ SELECT now() + interval '91 days' $$;

-- ---- What ran out goes

-- * At most so many rows; how many. The Worker's round calls it (health/upkeep.sql) and has asked who is calling.
CREATE FUNCTION core_end_passes(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n int; one uuid; lim constant int := greatest(coalesce(most, 1), 1);
BEGIN
  DELETE FROM public.pass p WHERE p.key IN (
    SELECT o.key FROM public.pass o WHERE o.until <= now() AND NOT coalesce(o.said ? 'address', false) ORDER BY o.until LIMIT lim FOR UPDATE SKIP LOCKED);
  GET DIAGNOSTICS n = ROW_COUNT;
  FOR one IN SELECT o.account FROM public.pass o WHERE o.until <= now() AND o.said ? 'address' ORDER BY o.until LIMIT greatest(lim - n, 0) LOOP
    PERFORM public.core_wait_on(one);                                               -- does anything still wait there (addresses.sql)
    n := n + 1;
  END LOOP;
  RETURN n;
END$$;
