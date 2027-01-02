-- The programs a person let in. Each has an Account of its own, one for each person and program: a Node of the Kind Program that belongs to the person, in a closed Group of its own.
-- Nobody signs in to it, and it goes with the person. «An agent has at most what its person has»: what the person loses is lost for it too.
--
-- Its Node says what it is called, and nothing else: whoever sees in a Group it was let into sees that (rules.sql). What it was let do stands in the table pass, as {"program"}:
--   given.groups        "all": wherever the person was let in, later too; or a list. In each of these it has a Right of its own
--   given.connections   the Connections it may go out through, out of those in these Groups
--   given.right         which Right it has there: see, change or keep. How far it goes with it by its key, rules.sql says. Who may change takes a job of this person too
--   way                 by which way in the person had come when they let it in: with that one it ends (passes.sql)
--   group               the Group it writes into when it says none. It is no Right, and counts only while the person has a Right there (core_my_group in groups.sql)
SET ROLE core_owner;

-- * Lets one in, or puts the new choice in place of the old one. By the person, signed in again. home: where its key goes; that stands in the Fact alone.
CREATE FUNCTION core_let_program(account uuid, program_key text, name text, home text, given jsonb, way_key text) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_own_programs(account); called constant text := left(coalesce(nullif(btrim(name), ''), home), 200); says constant text := jsonb_build_object('kind', 'Program', 'name', called)::text;
        its_key constant text := encode(sha256(convert_to('program:' || me || ':' || program_key, 'UTF8')), 'hex'); one uuid; by_itself boolean;
BEGIN
  PERFORM public.core_sign_in_first('let_program_in');
  PERFORM public.core_check_hash(program_key), public.core_check_given(given);
  IF coalesce(home, '') = '' THEN RAISE EXCEPTION 'where does its key go' USING ERRCODE = '22023'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.pass p WHERE p.key = way_key AND p.account = me AND p.said ? 'way') THEN PERFORM public.core_refuse(NULL); END IF;

  PERFORM 1 FROM public.node n WHERE n.id = me FOR NO KEY UPDATE;                                   -- the same program twice at once is one
  one := (SELECT p.account FROM public.pass p WHERE p.key = its_key);
  by_itself := public.core_begin_by_itself();
  IF one IS NULL THEN
    one := (SELECT made.id FROM public.core_make_account(NULL, says) made);
    UPDATE public.node n SET owner = me WHERE n.id = one;
    PERFORM public.core_make_own_group(one);
  ELSE
    UPDATE public.node n SET body = says, rev = n.rev + 1 WHERE n.id = one AND n.body <> says;
  END IF;
  INSERT INTO public.pass AS p (key, account, until, said) VALUES (its_key, one, 'infinity', jsonb_build_object('program', jsonb_build_object('way', way_key, 'given', given)))
  ON CONFLICT ON CONSTRAINT pass_pkey DO UPDATE SET said = jsonb_build_object('program', (p.said->'program') || (excluded.said->'program'));      -- where it writes stays
  PERFORM public.core_program_rights(me, one, given);
  PERFORM public.core_end_by_itself(by_itself);
  PERFORM public.core_note(me, jsonb_build_object('did', 'program_let_in', 'program', one, 'name', called, 'home', home));
  RETURN one;
END$$;

-- * In which Group it writes from now on when it says none. NULL: it has to say. By the person, and only a Group
-- where they work: not «all», and none that a Package brought.
CREATE FUNCTION core_program_works_in(account uuid, program uuid, "group" uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_own_programs(account);
BEGIN
  PERFORM 1 FROM public.node n WHERE n.id = program AND public.core_is_theirs(n.id, me) AND n.kind = 'Program' AND n.ended IS NULL FOR NO KEY UPDATE;
  IF NOT FOUND THEN PERFORM public.core_refuse(NULL); END IF;
  IF "group" = public.core_all_group() THEN RAISE EXCEPTION 'a program writes into a Group inside the whole Brain, and says so where it means all' USING ERRCODE = '23514'; END IF;
  IF "group" IS NOT NULL THEN PERFORM public.core_must('make', NULL, "group"); END IF;
  IF public.core_package_holding("group") IS NOT NULL THEN RAISE EXCEPTION 'what a Package brought is no place for people' USING ERRCODE = '23514'; END IF;
  UPDATE public.pass p SET said = jsonb_build_object('program', (p.said->'program') - 'group' || jsonb_strip_nulls(jsonb_build_object('group', "group"))) WHERE p.account = program AND p.said ? 'program';
END$$;

-- * Those of a person, for the person alone. since: when it was let in first. last_worked: when it last began a session, opened something in one or did a job in one; NULL: not
-- yet, or no session of it is kept any more (sessions_keep_days). at_group: where it writes when it says none; NULL: nothing was chosen, or the person has no Right there any more.
CREATE FUNCTION core_programs_of(account uuid) RETURNS TABLE (program uuid, name text, since timestamptz, given jsonb, last_worked timestamptz, at_group uuid) LANGUAGE plpgsql STABLE
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_own_programs(account, looks => true);
BEGIN
  RETURN QUERY
    SELECT n.id, public.core_json(n.body)->>'name', (SELECT f.at FROM public.fact f WHERE f.node = n.id ORDER BY f.id LIMIT 1), public.core_program_let(n.id)->'given',
           (SELECT max(s.used) FROM public.session s WHERE s.account = n.id), public.core_program_group(n.id, me)
      FROM public.node n WHERE n.owner = me AND n.kind = 'Program' AND n.ended IS NULL ORDER BY n.id;
END$$;

-- * Ends one for good, and in the same write all it could do: its keys, its Rights, and the jobs it took. A second time is no fault. Let in again, it is a new one.
CREATE FUNCTION core_end_program(account uuid, program uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_own_programs(account);
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = program AND public.core_is_theirs(n.id, me) AND n.kind = 'Program') THEN PERFORM public.core_refuse(NULL); END IF;
  PERFORM public.core_account_over(program, 'let_in_no_more');
END$$;

-- ---- What these ask

-- * What a program was let do: {"way", "given", "group"?}. NULL: this is no program, or it is over.
CREATE FUNCTION core_program_let(program uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT p.said->'program' FROM public.pass p WHERE p.account = $1 AND p.said ? 'program' $$;

-- The Group this program was given to write into, while its person still has a Right there; NULL: none.
CREATE FUNCTION core_program_group(program uuid, person uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT said.at FROM (SELECT (public.core_program_let($1)->>'group')::uuid AS at) said WHERE public.core_has($2, 'see', said.at) $$;

-- The caller, when they are this person, by their own hand: neither a program nor a job lets another one in, or ends it. looks: then by the key of their machine too.
CREATE FUNCTION core_own_programs(account uuid, looks boolean DEFAULT false) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_refuse(public.core_themselves(account, with_key => looks));
  RETURN account;
END$$;

-- All three are said, so that nothing is given by leaving a word out.
CREATE FUNCTION core_check_given(given jsonb) RETURNS void LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE list text;
BEGIN
  IF jsonb_typeof(given) IS DISTINCT FROM 'object' OR ARRAY(SELECT k FROM jsonb_object_keys(given) k ORDER BY k COLLATE "C") <> '{connections,groups,right}' OR public.core_right_of(given->>'right') IS NULL THEN
    RAISE EXCEPTION 'say all three: right, groups, connections' USING ERRCODE = '22023'; END IF;
  FOREACH list IN ARRAY ARRAY['groups', 'connections'] LOOP
    CONTINUE WHEN list = 'groups' AND given->list = '"all"';
    IF jsonb_typeof(given->list) <> 'array' OR jsonb_array_length(given->list) > 1000
       OR EXISTS (SELECT 1 FROM jsonb_array_elements(given->list) e WHERE jsonb_typeof(e) <> 'string' OR NOT pg_input_is_valid(e #>> '{}', 'uuid')) THEN
      RAISE EXCEPTION 'at most a thousand ids in a list, or "all" for the Groups' USING ERRCODE = '22023'; END IF;
  END LOOP;
END$$;

-- Its own Rights are exactly these from now on, by itself and in the name of its person: the one who calls. A program does not let itself in anywhere.
-- One gives only what one has oneself: a Group they are in, a Connection they see. Of the whole Brain it sees what its person does, or nobody's page would open for it.
-- A Connection is used only by whoever sees it, so one in a Group the program is not let into is refused here, and not when it is used.
CREATE FUNCTION core_program_rights(person uuid, program uuid, given jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  everywhere constant boolean := given->'groups' = '"all"'; gets constant smallint := public.core_link_of(public.core_right_of(given->>'right')); groups uuid[];
  everybody constant uuid := public.core_all_group(); sees constant smallint := public.core_link_of(public.core_right_of('see'));
  connections constant uuid[] := ARRAY(SELECT DISTINCT e::uuid FROM jsonb_array_elements_text(given->'connections') e);
BEGIN
  groups := CASE WHEN everywhere THEN ARRAY(SELECT g."group" FROM public.core_is_in(person) g WHERE coalesce(public.core_whose_group(g."group"), person) = person)      -- not those of their other agents
                 ELSE ARRAY(SELECT DISTINCT e::uuid FROM jsonb_array_elements_text(given->'groups') e) END;
  IF EXISTS (SELECT g FROM unnest(groups) g WHERE NOT public.core_has(person, 'see', g)) THEN PERFORM public.core_refuse(NULL); END IF;
  PERFORM public.core_must_see(VARIADIC connections);
  DELETE FROM public.link l WHERE l.src = program AND public.core_means(l.kind) = 'right' AND l.dst <> public.core_group_of_their_own(program)
                              AND NOT (l.dst = ANY (groups) AND l.kind = gets);
  INSERT INTO public.link (src, dst, kind) SELECT program, g, gets FROM unnest(groups) g ORDER BY g ON CONFLICT DO NOTHING;
  INSERT INTO public.link (src, dst, kind) SELECT program, everybody, sees WHERE everybody <> ALL (groups) AND public.core_has(person, 'see', everybody) ON CONFLICT DO NOTHING;
  IF EXISTS (SELECT unnest(connections) EXCEPT SELECT r.node FROM public.core_rights_on(program, connections) r) THEN
    RAISE EXCEPTION 'a program uses a Connection only when it is let into a Group where that is' USING ERRCODE = '22023'; END IF;
END$$;

-- "all", later too: where a person is let in, their programs that were given all come with them; and into the whole Brain each does, to see.
CREATE FUNCTION core_programs_come_along() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE began boolean; signed uuid; program record;
BEGIN
  IF coalesce(public.core_whose_group(NEW.dst), NEW.src) <> NEW.src THEN RETURN NULL; END IF;      -- the own Group of one agent is no place for another
  FOR program IN SELECT n.id, CASE WHEN said.given->'groups' = '"all"' THEN said.given->>'right' ELSE 'see' END AS gets FROM public.node n CROSS JOIN LATERAL (SELECT public.core_program_let(n.id)->'given' AS given) said
                  WHERE n.owner = NEW.src AND n.kind = 'Program' AND n.ended IS NULL AND (said.given->'groups' = '"all"' OR NEW.dst = public.core_all_group()) ORDER BY n.id LOOP
    began := public.core_begin_by_itself(); signed := public.core_write_as(NEW.src);
    INSERT INTO public.link (src, dst, kind) VALUES (program.id, NEW.dst, public.core_link_of(public.core_right_of(program.gets))) ON CONFLICT DO NOTHING;
    PERFORM public.core_write_as(signed), public.core_end_by_itself(began);
  END LOOP;
  RETURN NULL;
END$$;
CREATE TRIGGER d_programs_come_along AFTER INSERT ON link FOR EACH ROW WHEN (core_means(NEW.kind) = 'right') EXECUTE FUNCTION core_programs_come_along();

-- An Account that the Brain itself made, a program's or one that waited for an address, is over, and so is the Group it had for itself: nothing it had is left, and it says since when.
-- Whoever calls it has asked.
-- Here and not in life/ends.sql: that folder comes after this one, and ends what people keep.
CREATE FUNCTION core_account_over(account uuid, why text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE one constant uuid := account; own constant uuid := public.core_group_of_their_own(account); by_itself boolean; said bigint; part uuid;
BEGIN
  PERFORM 1 FROM public.node n WHERE n.id = one AND n.ended IS NULL FOR UPDATE;
  IF NOT FOUND THEN RETURN; END IF;
  by_itself := public.core_begin_by_itself();
  DELETE FROM public.link l WHERE l.src = one;
  DELETE FROM public.pass p WHERE p.account = one;                                                  -- its address, or what it was let do
  PERFORM public.core_end_by_itself(by_itself);
  FOREACH part IN ARRAY array_remove(ARRAY[own, one], NULL) LOOP
    said := public.core_add_fact(part, 'node.end', jsonb_build_object('reason', why));
    UPDATE public.node n SET ended = said WHERE n.id = part;
  END LOOP;
END$$;
