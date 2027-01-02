-- Asking to be erased, and thinking again. Each word is a Fact on the person's own Node, and the newest counts:
--   erase.asked {until} ──> the day comes ──> erase.stopped ──> erase.begun {nodes} ──> erase.done {nodes}
--        │                                        │              no way back from here
--        └──> erase.taken_back                    └──> erase.opened: it could not be done. The Account is open again, and in a day it is due anew
SET ROLE core_owner;

-- ---- What others call

-- * The person asks. The day comes when the Setting says; asked for already, it stays. Until then they may take it back. Refused with `last_keeper` while one of their Groups needs
-- another Keeper (core_erase_needs_keepers). keepers: who keeps which of them from now on, as in core_end_account; whoever asked already may still name one.
CREATE FUNCTION core_ask_erase(keepers jsonb DEFAULT '{}') RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid; stands record;
BEGIN
  PERFORM public.core_lock_first('[{"kind": 4, "ends": true}]', true);   -- two Keepers ask at once: the second sees that the first did. Before any row
  me := public.core_asker_of_erase();
  IF public.core_in_person() THEN PERFORM public.core_sign_in_first('erase_me'); END IF;          -- an act signed with their own key needs no login
  SELECT * INTO stands FROM public.core_erases_open(me);
  IF stands.state = 'under_way' THEN RAISE EXCEPTION 'it has begun' USING ERRCODE = '23514', DETAIL = 'under_way'; END IF;
  PERFORM public.core_name_keepers(me, keepers);
  IF stands.state = 'waiting' THEN RETURN; END IF;
  PERFORM public.core_name_another(ARRAY(SELECT n."group" FROM public.core_erase_needs_keepers() n), 'In some of your Groups others work, and nobody but you will keep them. Name another Keeper first.');
  PERFORM public.core_add_fact(me, 'erase.asked', jsonb_build_object('until', now() + make_interval(days => public.core_number('erase_after_days')::int)));
END$$;

-- * The caller's Groups that need another Keeper before they can be erased. A Keeper who asked to be erased before them counts as gone, until they take it back: else each of two
-- would wait for the other. On the day it is asked once more, of those who are there then (life/ends.sql).
CREATE FUNCTION core_erase_needs_keepers() RETURNS TABLE ("group" uuid) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE me constant uuid := public.core_caller();
BEGIN
  IF NOT public.core_is_persons_account(me) THEN RAISE EXCEPTION 'only a person can ask this' USING ERRCODE = '23514'; END IF;
  RETURN QUERY WITH behind AS MATERIALIZED (SELECT * FROM public.core_left_behind(me, true))
    SELECT * FROM public.core_left_without_keeper(ARRAY(SELECT b."group" FROM behind b WHERE b.stays), me || ARRAY(SELECT o.account FROM public.core_erases_open(NULL) o), ARRAY(SELECT b."group" FROM behind b WHERE b.empty));
END$$;

-- * What the caller sees now and will not see any more, for somebody asked to be erased: each Group that goes with them, its name and the day. From the moment they ask, until they take
-- it back. It is worked out anew each time: whoever comes into such a Group later is told too, and nothing of it is left with others once it is gone.
CREATE FUNCTION core_groups_going() RETURNS TABLE ("group" uuid, name text, due timestamptz) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE me constant uuid := public.core_by_hand();
BEGIN
  RETURN QUERY
    SELECT t."group", left(public.core_json(n.body)->>'name', 200), o.due
      FROM public.core_erases_open(NULL) o CROSS JOIN LATERAL public.core_their_groups(o.account, ARRAY(SELECT public.core_could_keep(o.account))) t
      JOIN public.core_groups_of(me) mine ON mine."group" = t."group" JOIN public.node n ON n.id = t."group"
     WHERE NOT t.stays AND NOT o.begun AND o.account <> me ORDER BY o.due, t."group";
END$$;

-- * They thought again.
CREATE FUNCTION core_take_erase_back() RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_asker_of_erase(); stands record;
BEGIN
  SELECT * INTO stands FROM public.core_erases_open(me);
  IF stands.state IS NULL THEN RETURN; END IF;
  IF stands.state = 'under_way' THEN RAISE EXCEPTION 'it has begun' USING ERRCODE = '23514', DETAIL = 'under_way'; END IF;
  PERFORM public.core_add_fact(me, 'erase.taken_back');
END$$;

-- * How it stands with the caller's own.
CREATE FUNCTION core_erase_of() RETURNS TABLE (state text, due timestamptz) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_caller();
BEGIN
  IF NOT public.core_is_account(me) THEN RAISE EXCEPTION 'only an Account can ask this' USING ERRCODE = '23514'; END IF;
  RETURN QUERY SELECT coalesce(o.state, 'none'), o.due FROM (SELECT 1) one LEFT JOIN public.core_erases_open(me) o ON true;
END$$;

-- * Whose day has come, the soonest first. begun: their Nodes go already. seconds: how long ago that began, or before that, how long ago they were stopped; NULL: not stopped yet.
CREATE FUNCTION core_erases_due(most int) RETURNS TABLE (account uuid, begun boolean, seconds bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('worker');
  RETURN QUERY SELECT o.account, o.begun, extract(epoch FROM now() - o.since)::bigint FROM public.core_erases_open(NULL) o WHERE o.due <= now() ORDER BY o.due LIMIT least(greatest(coalesce(most, 1), 1), 1000);
END$$;

-- ---- What the files of this folder ask

-- Every erase that was asked for and is not done, or with a person only theirs. `waiting`, or `under_way` once the Account is stopped. One that could not be done rests
-- for a day: so its person is let in for most of the time, may take it back meanwhile, and is still erased once what was broken is mended.
CREATE FUNCTION core_erases_open(person uuid) RETURNS TABLE (account uuid, state text, due timestamptz, begun boolean, since timestamptz) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT w.node, CASE WHEN w.op IN ('erase.stopped', 'erase.begun') THEN 'under_way' ELSE 'waiting' END,
         CASE w.op WHEN 'erase.opened' THEN w.at + interval '1 day' ELSE
           (SELECT (a.body->>'until')::timestamptz FROM public.fact a WHERE a.node = w.node AND a.source = 'core' AND a.body->>'op' = 'erase.asked' ORDER BY a.id DESC LIMIT 1) END,
         w.op = 'erase.begun', CASE WHEN w.op IN ('erase.stopped', 'erase.begun') THEN w.at END
    FROM (SELECT DISTINCT ON (f.node) f.node, f.at, f.body->>'op' AS op FROM public.fact f
           WHERE f.source = 'core' AND f.body->>'op' IN ('erase.asked', 'erase.taken_back', 'erase.stopped', 'erase.opened', 'erase.begun', 'erase.done') AND ($1 IS NULL OR f.node = $1)
           ORDER BY f.node, f.id DESC) w
   WHERE w.op IN ('erase.asked', 'erase.stopped', 'erase.opened', 'erase.begun') $$;

-- The person who asks: whoever may delete their own Group, or comes by an act they signed with their own key, which the API has checked: their Account may have ended, and then it has
-- no Right. Their Node is held, so of two words that come at once the second knows the first.
CREATE FUNCTION core_asker_of_erase() RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_caller();
BEGIN
  IF public.core_comes_by('erase') <> 'yes' THEN PERFORM public.core_must('delete', public.core_group_of_their_own(me)); END IF;
  PERFORM 1 FROM public.node n WHERE n.id = me FOR NO KEY UPDATE;
  RETURN me;
END$$;

