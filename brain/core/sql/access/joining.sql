-- How a person comes into a Group: both say yes. One side's yes waits for some days; the other's is that it joins. Then the Right is written. Whose yes counts, and what comes of the two,
-- rules.sql says: here they are said, shown and used up.
--
-- A yes is a Fact of the source `consent` on the person's Node: {"consent": "member", "group", "right": see | change | keep, "until", "by_address"?, "moved"?}. By themselves it is
-- theirs, by anybody else the Group's. moved: it was said to an address, and came here when that was proved (addresses.sql).
-- Used once, `consent.used` says so (nodes/facts.sql); and `consent.refused`, that the person said no to the Group's.
SET ROLE core_owner;

-- ---- A yes that waits

-- * A yes. From a Keeper of the Group: this one may come in, with this Right. From oneself: I want to. who: the id of an Account, or an address. Until when it holds.
-- gives: see, change or keep.
CREATE FUNCTION core_invite("group" uuid, who text, until timestamptz DEFAULT NULL, gives text DEFAULT 'see') RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  me constant uuid := public.core_by_hand(); here constant uuid := "group"; one uuid; hash text;
  asked constant int := public.core_right_of(gives);
  latest constant timestamptz := now() + make_interval(days => public.core_number('invitation_days')::int); last constant timestamptz := coalesce(until, latest);
BEGIN
  IF asked IS NULL THEN RAISE EXCEPTION 'the Right is see, change or keep' USING ERRCODE = '22023'; END IF;
  IF last <= now() OR last > latest + interval '1 minute' THEN                        -- a minute more, for two clocks that differ
    RAISE EXCEPTION 'one side''s yes waits until % at the latest', latest USING ERRCODE = '22023'; END IF;
  IF pg_input_is_valid(who, 'uuid') THEN one := who::uuid;
  ELSIF public.core_address(who) IS NULL THEN RAISE EXCEPTION 'whom: the id of an Account, or an email address' USING ERRCODE = '22023'; END IF;

  IF one = me THEN
    PERFORM public.core_refuse(public.core_may_say_yes(asked));
    IF NOT public.core_has(me, 'join', here) THEN PERFORM public.core_must_see(here); END IF;
  ELSE
    PERFORM public.core_must('give', here), public.core_refuse(public.core_gives(me, here, asked), here);
    IF one IS NULL THEN
      IF NOT public.core_switched_on('share_outside') THEN      -- whoever comes by an address comes into the Brain
        RAISE EXCEPTION 'a Keeper of the Brain does not let anything go to an email address' USING ERRCODE = '23514'; END IF;
      one := public.core_waiting_account(who); hash := public.core_address_key(who);
    ELSIF NOT public.core_is_person(one) OR public.core_is_waiting(one) THEN
      RAISE EXCEPTION 'no such person' USING ERRCODE = '23514'; END IF;
    PERFORM public.core_refuse(public.core_may_invite(one, here, hash), here);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.node g WHERE g.id = here AND g.kind = 'Group' AND g.ended IS NULL) THEN RAISE EXCEPTION 'nobody joins this one' USING ERRCODE = '22023'; END IF;
  -- Somebody who has it already is not asked. By an address it is written all the same, and waits until its day: else whoever typed it would hear that the address is known here
  IF hash IS NULL AND public.core_has_right(one, here, asked) THEN RETURN last; END IF;
  INSERT INTO public.fact (node, body, source)
    VALUES (one, jsonb_strip_nulls(jsonb_build_object('consent', 'member', 'group', here, 'right', gives, 'until', last, 'by_address', hash)), 'consent');
  PERFORM public.core_wait_on(one);
  RETURN last;
END$$;

-- * Who asks to be let into a Group the caller keeps, and until when. What was said to an address asks nobody in, also where it came to whoever had typed it. What waits for the caller
-- themselves: core_waits_for_me.
CREATE FUNCTION core_who_asks_in("group" uuid) RETURNS TABLE (account uuid, until timestamptz) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  PERFORM public.core_by_hand(), public.core_must_keep($1, looks => true);
  RETURN QUERY SELECT f.node, y.until FROM public.fact f JOIN public.node n ON n.id = f.node AND n.ended IS NULL JOIN LATERAL public.core_yeses(f.node, $1) y ON y.id = f.id
                WHERE f.source = 'consent' AND f.body->>'group' = $1::text AND f.by = f.node AND NOT f.body ? 'by_address' ORDER BY f.id;
END$$;

-- * Which addresses the caller themselves has asked into Groups they keep, one line for each Group and address, until its day or until they came in by it:
-- of somebody who was in already it says nothing else than of a stranger. The newest first, before the number `below`. gives: 2 see, 3 change, 4 keep. A program is told none of it.
-- Decides nothing: it lists what the caller themselves asked, and core_has answers.
CREATE FUNCTION core_sent(below bigint, most int) RETURNS TABLE (address text, at_node uuid, gives smallint, until timestamptz, "by" uuid, at timestamptz, seq bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT p.said->>'address', (f.body->>'group')::uuid, public.core_link_of(public.core_right_of(f.body->>'right')), (f.body->>'until')::timestamptz, f.by, f.at, f.seq
    FROM public.fact f LEFT JOIN public.pass p ON p.key = f.body->>'by_address' AND p.said ? 'address'
   WHERE f.by = public.core_for_myself() AND f.source = 'consent' AND f.body->>'consent' = 'member' AND f.body ? 'by_address' AND NOT f.body ? 'moved' AND ($1 IS NULL OR f.seq < $1)
     AND (f.body->>'until')::timestamptz > now() AND public.core_has(public.core_for_myself(), 'decide', (f.body->>'group')::uuid)
     AND NOT EXISTS (SELECT 1 FROM public.fact u JOIN public.fact y ON y.node = u.node AND y.id = (u.body->>'consent')::bigint AND y.seq >= f.seq      -- they came, and may have left since
                      WHERE u.node = p.account AND u.source = 'core' AND u.body->>'op' = 'consent.used' AND y.body->>'group' = f.body->>'group' AND y.body->>'by_address' = f.body->>'by_address')
     AND NOT EXISTS (SELECT 1 FROM public.fact newer WHERE newer.by = f.by AND newer.source = 'consent' AND newer.body->>'consent' = 'member' AND newer.body->>'group' = f.body->>'group'
                        AND newer.body->>'by_address' = f.body->>'by_address' AND NOT newer.body ? 'moved' AND newer.seq > f.seq)
   ORDER BY f.seq DESC LIMIT $2 $$;

-- ---- What waits for me, my yes and my no

-- * Into which Groups others ask the caller, and wait for their word: with which Right, who asks, until when. The newest first.
-- Of a stranger no more than core_may_ask_one says, with those the caller said no to; the rest is kept, and is there once they are no stranger any more. What was
-- said no to is not asked again.
-- Decides nothing: it lists what core_yeses, core_is_known_to and core_may_ask_one answer.
CREATE FUNCTION core_waits_for_me() RETURNS TABLE (node uuid, kind text, title text, gives text, "by" uuid, name text, picture text, address text, until timestamptz, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me constant uuid := public.core_by_hand();
BEGIN
  RETURN QUERY
    WITH waits AS MATERIALIZED (
           SELECT DISTINCT ON (y.at_group) y.id, y.at_group, y.by AS giver, f.body->>'right' AS gives, y.until, f.at,
                  coalesce((SELECT a.no FROM public.core_answers(me, y.by) a WHERE a.about = y.at_group::text ORDER BY a.id DESC LIMIT 1), false) AS refused
             FROM public.core_yeses(me) y JOIN public.fact f ON f.node = me AND f.id = y.id
              WHERE y.by_group AND NOT public.core_has_right(me, y.at_group, y."right")      -- they have it already (core_invite)
              ORDER BY y.at_group, refused, y."right" DESC, y.id DESC),
         givers AS MATERIALIZED (
           SELECT g.giver, public.core_is_known_to(me, g.giver) AS known, (SELECT count(*) FROM public.core_answers(me, g.giver) a WHERE a.no) AS refused
             FROM (SELECT DISTINCT w.giver FROM waits w) g),
         asked AS (
           SELECT w.*, row_number() OVER (PARTITION BY w.giver ORDER BY w.id) + g.refused AS place, g.known FROM waits w JOIN givers g ON g.giver = w.giver WHERE NOT w.refused)
    SELECT n.id, n.kind, left(coalesce(public.core_json(n.body)->>'title', public.core_json(n.body)->>'name'), 200), w.gives, w.giver,
           nullif(left(f.body->>'name', 200), ''), left(f.body->>'picture', 4000), public.core_address_proved(w.giver), w.until, w.at
      FROM asked w JOIN public.node n ON n.id = w.at_group AND n.ended IS NULL LEFT JOIN LATERAL (SELECT public.core_json(g.body) AS body FROM public.node g WHERE g.id = w.giver) f ON true
     WHERE public.core_may_ask_one(w.known, w.place) = 'yes' ORDER BY w.id DESC;
END$$;

-- * The one way in. The caller says yes to being in this Group, when the Group has. Who keeps it brings in everybody else with whom both have said yes. It is given in the name of the Keeper
-- whose yes it was. Who came in; nobody: nothing waited, or they had it. 42501: nothing waits for the caller, who does not see the Group either, if there is one.
CREATE FUNCTION core_accept("group" uuid) RETURNS uuid[] LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  me constant uuid := public.core_by_hand(); here constant uuid := "group"; asked boolean; why text; agreed uuid[] := '{}'; came uuid[] := '{}'; one uuid; yes record; by_itself boolean; signed uuid;
BEGIN
  SELECT public.core_has(me, 'join', here), public.core_may('join', here) INTO asked, why;           -- in one statement: another window may say the same yes just now
  IF asked THEN PERFORM public.core_refuse(why); agreed := ARRAY[me]; END IF;
  IF public.core_may('give', here) = 'yes' THEN agreed := agreed || ARRAY(SELECT DISTINCT a.account FROM public.core_who_asks_in(here) a WHERE a.account <> me ORDER BY 1);
  ELSIF NOT asked THEN PERFORM public.core_must_see(here); END IF;

  IF agreed <> '{}' THEN PERFORM public.core_lock_first('[{"kind": 3, "ends": true}]', true); END IF;      -- before any row, as whoever leaves does
  FOREACH one IN ARRAY agreed LOOP
    PERFORM 1 FROM public.node n WHERE n.id = one AND n.ended IS NULL FOR NO KEY UPDATE;             -- one yes lets in once
    CONTINUE WHEN NOT FOUND;
    SELECT c."right", c."by" INTO yes FROM public.core_both_said_yes(one, here) c WHERE public.core_gives(c."by", here, c."right") = 'yes';
    CONTINUE WHEN NOT FOUND;
    IF NOT public.core_has_right(one, here, yes."right") THEN came := came || one; END IF;
    PERFORM public.core_add_fact(one, 'consent.used', jsonb_build_object('consent', y.id)) FROM public.core_yeses(one, here) y ORDER BY y.id;      -- what both said is used up
    by_itself := public.core_begin_by_itself(); signed := public.core_write_as(yes."by");
    INSERT INTO public.link AS x (src, dst, kind) VALUES (one, here, public.core_link_of(yes."right")) ON CONFLICT (src, kind, dst) DO UPDATE SET until = NULL WHERE x.until IS NOT NULL;
    PERFORM public.core_write_as(signed), public.core_end_by_itself(by_itself);
  END LOOP;
  RETURN came;
END$$;

-- * The caller says no to it. Whoever asked is a stranger from now on, unless the caller sees them in a Group, and hears nothing of it.
CREATE FUNCTION core_decline(node uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_by_hand();
BEGIN
  PERFORM 1 FROM public.node n WHERE n.id = me FOR NO KEY UPDATE;
  PERFORM public.core_add_fact(me, 'consent.refused', jsonb_build_object('consent', y.id)) FROM public.core_yeses(me, $1) y WHERE y.by_group ORDER BY y.id;
  IF NOT FOUND THEN PERFORM public.core_refuse(NULL); END IF;
END$$;

-- What this Account answered this giver, by its own word: about which Group, and whether it said no. The newest holds.
CREATE FUNCTION core_answers(account uuid, giver uuid) RETURNS TABLE (id bigint, about text, no boolean) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT a.id, f.body->>'group', a.body->>'op' = 'consent.refused' FROM public.fact f JOIN public.fact a ON a.node = f.node AND a.source = 'core' AND a.body->>'consent' = f.id::text
   WHERE f.node = $1 AND f.source = 'consent' AND f.by = $2 AND a.body->>'op' IN ('consent.used', 'consent.refused') $$;

-- Did this person once ask them in somewhere, or is the address they proved in some record of a Group of theirs.
CREATE FUNCTION core_asked_or_noted(person uuid, giver uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE groups constant uuid[] := ARRAY(SELECT g."group" FROM public.core_groups_of(person) g WHERE g."group" <> public.core_all_group());      -- what everybody sees is nobody's own record
BEGIN
  RETURN EXISTS (SELECT 1 FROM public.fact f WHERE f.by = person AND f.node = giver AND f.body->>'consent' = 'member' AND f.source = 'consent')
      OR EXISTS (SELECT 1 FROM public.pass p JOIN public.node n
                     ON n.holders <> '{}' AND n.holders && groups AND public.core_words_of(n.body) @> ARRAY[public.core_word_of('email', p.said->'address')]
                    AND n.ended IS NULL AND n.id NOT IN (giver, person) AND public.core_json(n.body)->'email' = p.said->'address'
                  WHERE p.account = giver AND p.said ? 'address');
END$$;
