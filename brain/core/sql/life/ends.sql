-- How a Node ends and comes back. A Node is ended, never deleted: a Fact says so (node.end), and node.ended is the number of that Fact. One that lives has none.
--
-- An ended Node is read and changed as before; lists leave it out. Its links stay. A Group that ended gives nobody a Right meanwhile, and nothing that stands in it is reached
-- (access/rules.sql); once it is back, all is as it was. So none ends by which another Group is kept that nobody else keeps.
-- A link of kind 6, owned by, ties the life of one Node to another: it ends once all its owners have ended, and comes back when one of them does.
-- An act is judged when it is done, for every Node it reaches: with an owner ends what whoever ends it may end themselves, whoever tied it. The rest stays, and they are told how
-- much of what they see did (core_stayed). What the Brain ends takes all along. That is done in the
-- same write as the owner's end. Where it is more than a write should hold, and however else an owner ended, the Worker sees to it, a little at a time.
-- An Account ends only when each Group where others may change something has another Keeper: one is named before, nobody becomes it by themselves. So too for a Group that was deleted:
-- whoever brings it back finds it kept. With it end the Groups it alone
-- keeps and in which nobody else may change anything.
SET ROLE core_owner;

-- ---- What others call

-- * Ends it, for a caller who may. NULL: it had ended already.
CREATE FUNCTION core_end_node(node uuid, why text) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE x constant uuid := core_end_node.node; a_group constant boolean := EXISTS (SELECT 1 FROM public.node n WHERE n.id = x AND n.kind = 'Group'); said bigint; kept uuid[];
BEGIN
  IF a_group THEN PERFORM public.core_lock_first('[{"kind": 4, "ends": true}]', true); END IF;      -- nobody leaves a Group meanwhile that this one keeps. Before any row
  IF a_group AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = x AND n.ended IS NOT NULL) AND public.core_may_see(x) THEN RETURN NULL; END IF;
  PERFORM public.core_may_end(x);
  IF a_group THEN kept := ARRAY(SELECT k FROM public.core_groups_around(ARRAY(SELECT public.core_groups_inside(ARRAY[x]))) g CROSS JOIN LATERAL public.core_could_keep(g.start) k
                                WHERE g.steps = 0 AND g.open);      -- by what still lives. Once it has ended it keeps nothing
    kept := ARRAY(SELECT public.core_at_stake(kept));
    kept := ARRAY(SELECT unnest(kept) INTERSECT SELECT unnest(public.core_keeps_for_good(kept, '{}', '{}'))); END IF;      -- one that nobody kept before stops nobody
  said := public.core_end_do(x, why);
  PERFORM public.core_must_stay_kept(kept);
  IF said IS NOT NULL THEN PERFORM public.core_take_along(x); END IF;
  RETURN said;
END$$;

-- * Brings it back. NULL: it had not ended. Then nothing is written, so whoever sees it hears just that.
-- It is asked before anything is written, or a refusal of the write would tell what it is to somebody who does not see it. What comes back into a Site goes out again: that asks to show it too.
-- A Group that nobody would keep stays ended. One that stands in it and that nobody would keep does too, with all in it: the rest comes back (core_leave_ended).
CREATE FUNCTION core_bring_back(node uuid, why text) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE a_group constant boolean := EXISTS (SELECT 1 FROM public.node n WHERE n.id = core_bring_back.node AND n.kind = 'Group'); said bigint;
BEGIN
  IF a_group THEN PERFORM public.core_lock_first('[{"kind": 4, "ends": true}]', true); END IF;      -- its Keeper does not go meanwhile. Before any row
  IF public.core_may_see(core_bring_back.node) AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = core_bring_back.node AND n.ended IS NULL) THEN RETURN NULL; END IF;
  PERFORM public.core_may_end(core_bring_back.node);
  IF EXISTS (SELECT 1 FROM public.core_in_sites(ARRAY[core_bring_back.node])) THEN PERFORM public.core_must('show', core_bring_back.node); END IF;
  said := public.core_unend_do(core_bring_back.node, why, (SELECT n.ended FROM public.node n WHERE n.id = core_bring_back.node));
  IF a_group AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = core_bring_back.node AND n.ended IS NOT NULL) THEN
    RAISE EXCEPTION 'nobody keeps it any more: it comes back once a person does' USING ERRCODE = '23514', DETAIL = 'last_keeper'; END IF;
  IF said IS NOT NULL THEN PERFORM public.core_take_along(core_bring_back.node); END IF;
  RETURN said;
END$$;

-- * Ends the Account of a person: they themselves, or a Keeper of the whole Brain for somebody who left. keepers: {"<Group>": "<who keeps it from now on>"}, for each Group that needs
-- another one (core_may_take_over). They are in that Group already, so nobody is asked for a second yes. The Groups that go with the Account end too. All of it in one write, or
-- nothing. NULL: it had ended already.
CREATE FUNCTION core_end_account(person uuid, keepers jsonb DEFAULT '{}') RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE said bigint; go uuid[];
BEGIN
  PERFORM public.core_lock_first('[{"kind": 4, "ends": true}]', true);   -- nobody leaves one of these Groups while it is looked who is in it. Before any row
  PERFORM public.core_may_end_account(person);
  IF NOT public.core_is_person(person) THEN RETURN NULL; END IF;
  go := public.core_groups_that_end_with(person);
  PERFORM public.core_name_keepers(person, keepers);
  said := public.core_end_do(person, 'account');
  PERFORM public.core_end_do(g, 'owner', said) FROM unnest(go) g;
  PERFORM public.core_take_along(person);
  RETURN said;
END$$;

-- * Who could keep each Group that needs another Keeper before this Account ends: a line for everybody whom the caller can name. NULL, to the person themselves: nobody is in it, and then it
-- needs none to end the Account. NULL, to anybody else: they can name nobody there, and the end is refused. For whoever may end it. Of the Group they
-- learn no more than who is in it; to the person themselves both are named, for of a Group that was deleted they see nothing any more.
CREATE FUNCTION core_may_take_over(person uuid) RETURNS TABLE ("group" uuid, account uuid, group_name text, account_name text) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_may_end_account(person);
  RETURN QUERY SELECT h."group", h.account, left(public.core_json(g.body)->>'name', 200), left(public.core_json(a.body)->>'name', 200) FROM public.core_could_be_named(person) h
    LEFT JOIN public.node g ON g.id = h."group" AND person = public.core_caller() LEFT JOIN public.node a ON a.id = h.account AND person = public.core_caller();
END$$;

-- * Gives each of these Groups of this person its Keeper from now on, and asks nobody who they are: whoever calls it has the lock and has asked. keepers: as in core_end_account.
-- A limit set there for them goes with it, where whoever acts may lift it (core_not_theirs_to_lift): who is held back there does not keep it. One set further out stays, for whoever keeps that one.
CREATE FUNCTION core_name_keepers(person uuid, keepers jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE by_itself boolean; stays uuid[];
BEGIN
  IF person <> public.core_caller() AND EXISTS (SELECT 1 FROM jsonb_each_text(keepers) k WHERE k.value = public.core_caller()::text) THEN
    RAISE EXCEPTION 'Nobody makes themselves the Keeper. Name somebody else who is in that Group, or leave it first, or limit this person in «all» and end nothing.' USING ERRCODE = '23514', DETAIL = 'last_keeper'; END IF;
  IF EXISTS (SELECT 1 FROM jsonb_each_text(keepers) k
              WHERE NOT EXISTS (SELECT 1 FROM public.core_heirs_of(person) h WHERE h."group"::text = k.key AND h.account::text = k.value)) THEN
    RAISE EXCEPTION 'a Keeper is named where one is needed, and from those who are in that Group' USING ERRCODE = '23514', DETAIL = 'not_there'; END IF;
  stays := public.core_not_theirs_to_lift(person, ARRAY(SELECT k.key::uuid FROM jsonb_each_text(keepers) k));
  by_itself := public.core_begin_by_itself();                            -- this person may have no Right in these Groups: in one that was deleted nobody has
  INSERT INTO public.link (src, dst, kind) SELECT k.value::uuid, k.key::uuid, 4 FROM jsonb_each_text(keepers) k ORDER BY k.key ON CONFLICT (src, kind, dst) DO UPDATE SET until = NULL;
  PERFORM public.core_limits_go(ARRAY[k.key::uuid], k.value::uuid) FROM jsonb_each_text(keepers) k WHERE k.key::uuid <> ALL (stays);
  PERFORM public.core_end_by_itself(by_itself);
END$$;

-- * Of one that ended: how many Nodes, of those the caller sees, belong to nothing any more that lives, and live on, because whoever ended it may not end them. Of one that came back,
-- for whoever may end it: how many Groups, of those in it and of what came back with it, stayed ended, for nobody keeps them, seen or not. Which, nobody is told.
CREATE FUNCTION core_stayed(node uuid) RETURNS int LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE gone(id) AS (
    SELECT n.id FROM public.node n WHERE n.id = $1 AND n.ended IS NOT NULL
    UNION SELECT n.id FROM gone g JOIN public.link l ON l.dst = g.id AND l.kind = 6 JOIN public.node n ON n.id = l.src AND n.ended IS NOT NULL),
  back(id, fact) AS (
    SELECT m, (SELECT max(f.id) FROM public.fact f WHERE f.node = m AND f.body->>'op' IN ('node.end', 'node.unend')) FROM unnest(public.core_may_end_of(ARRAY[$1])) m
    UNION SELECT f.node, f.id FROM back b JOIN public.link l ON l.dst = b.id AND l.kind = 6 JOIN public.fact f ON f.node = l.src AND f.body @> jsonb_build_object('op', 'node.unend', 'because', b.fact))
  SELECT (SELECT count(*) FROM public.core_access(ARRAY(
    SELECT n.id FROM gone g JOIN public.link l ON l.dst = g.id AND l.kind = 6 JOIN public.node n ON n.id = l.src AND n.ended IS NULL
     WHERE NOT EXISTS (SELECT 1 FROM public.link o JOIN public.node w ON w.id = o.dst AND w.ended IS NULL WHERE o.src = n.id AND o.kind = 6))))::int
       + (SELECT count(*) FROM back b CROSS JOIN LATERAL public.core_groups_inside(ARRAY[b.id]) i JOIN public.fact e ON e.node = i AND e.body @> jsonb_build_object('reason', 'no_keeper', 'because', b.fact))::int $$;

-- * Of these Nodes, ends those whose owners have ended, and brings those back that one of them lives again for, at most so many; how many. Which are to be looked at,
-- work/owned.sql knows from the news. As many as `most`: some may be left. What such a Node owns itself is due once it has ended: at the next call.
-- judged: whoever calls it has asked already for each of these.
CREATE FUNCTION core_end_owned(parts uuid[], most int, judged boolean DEFAULT false) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE due record; n int := 0;
BEGIN
  FOR due IN SELECT * FROM public.core_owned_due(parts, most, judged) LOOP
    IF due.ended IS NULL THEN PERFORM public.core_end_do(due.node, 'owner', due.because); ELSE PERFORM public.core_unend_do(due.node, 'owner', due.ended, due.because); END IF;
    n := n + 1;
  END LOOP;
  RETURN n;
END$$;

-- * What was asked of a person and nobody answered in time ends too, at most so many; how many. Such a question is a Node of the Kind Waiting, and `until` in it says
-- how long it may be answered. One that says no time was never a question.
CREATE FUNCTION core_end_late(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE x uuid; n int := 0;
BEGIN
  FOR x IN SELECT w.id FROM (SELECT v.id, public.core_json(v.body)->>'until' AS until FROM public.node v WHERE v.kind = 'Waiting' AND v.ended IS NULL) w
            WHERE CASE WHEN pg_input_is_valid(w.until, 'timestamptz') THEN w.until::timestamptz <= now() ELSE true END ORDER BY w.id LIMIT most LOOP
    IF public.core_end_do(x, 'too_late') IS NOT NULL THEN n := n + 1; END IF;
  END LOOP;
  RETURN n;
END$$;

-- * Ends it and asks nobody who they are: every end goes through here but that of a Grant (access/grants.sql) and of an Account of the Brain (access/programs.sql), and
-- whoever calls it has asked. NULL: it had ended already.
CREATE FUNCTION core_end_do(node uuid, why text, because bigint DEFAULT NULL) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE x constant uuid := core_end_do.node; a_person constant boolean := public.core_is_person(core_end_do.node); said bigint; empty uuid[];
BEGIN
  IF a_person THEN PERFORM public.core_lock_first('[{"kind": 4, "ends": true}]', true); END IF;       -- of two Keepers who end at once the second is the last one. Before any row
  PERFORM 1 FROM public.node n WHERE n.id = x AND n.ended IS NULL FOR UPDATE;              -- one end of a Node at a time, and no link to it is written meanwhile
  IF NOT FOUND THEN RETURN NULL; END IF;
  IF x IN (public.core_all_group(), public.core_worker_account(), public.core_broker_account()) THEN RAISE EXCEPTION 'it never ends: the Brain acts through it' USING ERRCODE = '23514'; END IF;
  -- Where nobody is who could be named, a Group rests with the Account, and nobody loses anything. Not so «all», for nobody could ever keep the Brain again. Nor when it is erased: then
  -- the person settles it first.
  IF a_person THEN
    PERFORM public.core_name_another(ARRAY(SELECT h."group" FROM public.core_heirs_of(x, why = 'erase') h WHERE h.account IS NOT NULL OR why = 'erase' OR h."group" = public.core_all_group()),
                                     'In some of these Groups others work, and nobody else keeps them. Name another Keeper first, or lift the limits there.');
    IF why <> 'erase' THEN
      empty := public.core_limits_left_behind(x);
      PERFORM public.core_name_another(public.core_not_theirs_to_lift(x, empty, 1),
        'In some of these Groups nobody would be left, and a limit there is not yours to lift. Limit this person in «all» instead, or let them end the Account themselves.'); END IF; END IF;
  said := public.core_add_fact(x, 'node.end', jsonb_strip_nulls(jsonb_build_object('reason', why, 'because', because)));
  UPDATE public.node n SET ended = said WHERE n.id = x;
  IF empty <> '{}' THEN PERFORM public.core_limits_go(empty); END IF;
  RETURN said;
END$$;

-- * Undoes this end, and asks nobody who they are either. NULL: it is not the end the Node has now.
CREATE FUNCTION core_unend_do(node uuid, why text, ended bigint, because bigint DEFAULT NULL) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE said bigint;
BEGIN
  UPDATE public.node n SET ended = NULL WHERE n.id = core_unend_do.node AND n.ended = core_unend_do.ended;
  IF NOT FOUND THEN RETURN NULL; END IF;
  said := public.core_add_fact(core_unend_do.node, 'node.unend', jsonb_strip_nulls(jsonb_build_object('reason', why, 'because', because, 'undoes', core_unend_do.ended)));
  PERFORM public.core_leave_ended(core_unend_do.node, said);
  RETURN said;
END$$;

-- * Takes these Nodes away for good, with their links, while they are there (nodes/inside.sql), and all that hangs on them. Whoever calls it has the lock of filings alone, and has
-- judged that they go.
CREATE FUNCTION core_take_away(goes uuid[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
BEGIN
  PERFORM public.core_mark('erase');
  DELETE FROM public.link l WHERE l.src = ANY (goes) OR l.dst = ANY (goes);
  DELETE FROM public.node n WHERE n.id = ANY (goes);
  PERFORM public.core_unmark('erase');
END$$;

-- ---- What only this file uses

-- A Group has come back, by whatever way: if nobody keeps it any more it ends again, and so does each in it that nobody keeps, with what stands in that: what it was kept by is still
-- deleted, or it came so from an older Brain. Else the one Group would hold all the others back for good. The Brain signs it, for whoever brought the Group back may not know what is in it.
CREATE FUNCTION core_leave_ended("group" uuid, because bigint) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE unkept uuid[] := ARRAY(SELECT public.core_left_without_keeper(ARRAY(SELECT public.core_groups_inside(ARRAY[$1])))); signed uuid;
BEGIN
  IF unkept = '{}' THEN RETURN; END IF;
  signed := public.core_write_as(public.core_worker_account());
  PERFORM public.core_end_do(u, 'no_keeper', $2) FROM unnest(unkept) u WHERE NOT EXISTS (SELECT 1 FROM public.core_groups_around(ARRAY[u]) w WHERE w.steps > 0 AND w."group" = ANY (unkept));
  PERFORM public.core_write_as(signed);
END$$;

-- What belongs to this Node ends or comes back with it, and what belongs to that, as far as the caller may do it themselves: a Site first, for through it others see. At most a
-- hundred; the rest is news, and the Worker follows it. The Brain signs it and not whoever is there, as when the Worker does it.
CREATE FUNCTION core_take_along(node uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE owners uuid[] := ARRAY[core_take_along.node]; rest int := 100; did int; signed uuid; by_itself boolean;
BEGIN
  LOOP
    owners := ARRAY(SELECT n.id FROM public.node n WHERE n.id = ANY (public.core_may_end_of(ARRAY(SELECT l.src FROM public.link l WHERE l.dst = ANY (owners) AND l.kind = 6)))
                     ORDER BY n.kind <> 'Site', n.id LIMIT rest);
    EXIT WHEN owners = '{}';
    signed := public.core_write_as(public.core_worker_account()); by_itself := public.core_begin_by_itself();
    did := public.core_end_owned(owners, rest, true);
    PERFORM public.core_end_by_itself(by_itself), public.core_write_as(signed);
    rest := rest - did;
    EXIT WHEN did = 0 OR rest = 0;
  END LOOP;
END$$;

-- Refuses, unless the caller may end this Account: with it goes the Group this person has for themselves, so whoever may delete that one. For their own they sign in again first.
CREATE FUNCTION core_may_end_account(person uuid) RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must('delete', public.core_group_of_their_own(person));
  IF person = public.core_caller() THEN PERFORM public.core_sign_in_first('erase_me'); END IF;       -- of a Keeper it is asked where their Group asks it
END$$;

-- Refuses, unless the caller may end this Node, or bring it back: to end a Group is to delete it, and any other Node is written so, or decided. An Account of a person ends by
-- core_end_account or by the erase, and one of the Brain by access/programs.sql.
CREATE FUNCTION core_may_end(node uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE x constant uuid := core_may_end.node; kind constant text := (SELECT n.kind FROM public.node n WHERE n.id = x);
BEGIN
  PERFORM public.core_must(public.core_act_for(kind, ends => true), x);
  IF public.core_is_account(x) THEN RAISE EXCEPTION 'an Account does not end as a Node does' USING ERRCODE = '23514'; END IF;
END$$;

-- What the links of kind 6 say is still to be done for these Nodes. `ended` NULL: all its owners have ended, so it ends too, because of the latest of those ends. Else
-- it ended with its owners and one of them lives again: that end is undone. Unless it is judged already, each is asked of whoever ended that owner, or brought it back.
-- Decides nothing: it finds what is due, and core_has_all and core_has answer for whoever ended the owner.
CREATE FUNCTION core_owned_due(parts uuid[], most int, judged boolean) RETURNS TABLE (node uuid, ended bigint, because bigint) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH owned AS (
    SELECT l.src, bool_or(o.ended IS NULL) AS lives, max(o.ended) AS because
      FROM unnest(parts) p(id) JOIN public.link l ON l.src = p.id AND l.kind = 6 JOIN public.node o ON o.id = l.dst GROUP BY l.src),
  due AS MATERIALIZED (
    SELECT n.id, n.kind, n.ended, by_whom.because, by_whom.who
      FROM owned q JOIN public.node n ON n.id = q.src AND (n.ended IS NOT NULL) = q.lives
      CROSS JOIN LATERAL (
        SELECT f.id AS because, CASE WHEN NOT judged THEN CASE WHEN f.id IS NULL THEN l.by ELSE public.core_who_did(f.node, f.id) END END AS who
          FROM public.link l JOIN public.node o ON o.id = l.dst LEFT JOIN public.fact f ON f.node = o.id AND f.source = 'core'
               AND CASE WHEN q.lives THEN f.body->>'op' = 'node.unend' AND f.id > n.ended ELSE f.id = q.because END
         WHERE l.src = n.id AND l.kind = 6 AND (o.ended IS NULL OR o.ended = q.because) ORDER BY f.id DESC NULLS LAST LIMIT 1) by_whom
     WHERE CASE WHEN q.lives THEN EXISTS (SELECT 1 FROM public.fact f WHERE f.node = n.id AND f.id = n.ended AND f.body->>'reason' = 'owner')
                -- somebody brought it back after its owners ended: then it stays, until another owner is tied to it or ends
                ELSE coalesce((SELECT f.body->>'op' <> 'node.unend' FROM public.fact f
                                WHERE f.node = n.id AND f.id > q.because AND f.source = 'core'
                                  AND (f.body->>'op' = 'node.unend' OR (f.body->>'op' = 'link.add' AND f.body->>'side' = 'src' AND f.body->>'kind' = '6'))
                                ORDER BY f.id DESC LIMIT 1), true) END
       -- never these: «all», what acts, and an installed Package: it belongs to the Group it is installed at, and outlives the person who installed it
       AND n.id <> public.core_all_group() AND NOT public.core_is_account(n.id)
       AND NOT EXISTS (SELECT 1 FROM public.core_installed() i WHERE i.id = n.id)),
  asks AS MATERIALIZED (
    SELECT d.who, public.core_act_for(d.kind, ends => true, goes_out => d.id IN (SELECT s FROM public.core_in_sites(ARRAY(SELECT b.id FROM due b WHERE b.ended IS NOT NULL)) s)) AS act, d.id
      FROM due d WHERE NOT judged AND d.who <> public.core_worker_account()),
  may AS MATERIALIZED (
    SELECT f.node FROM (SELECT a.who, a.act, array_agg(a.id) AS ids FROM asks a WHERE a.act <> 'delete' GROUP BY 1, 2) g CROSS JOIN LATERAL public.core_has_all(g.who, g.act, g.ids) f(node)
    UNION SELECT a.id FROM asks a WHERE a.act = 'delete' AND public.core_has(a.who, a.act, a.id))
  SELECT d.id, d.ended, d.because FROM due d WHERE judged OR d.who = public.core_worker_account() OR d.id IN (SELECT m.node FROM may m) ORDER BY d.id LIMIT most $$;

-- Who did what this Fact says: where it came by the end or the return of an owner, whoever did that. The Worker: the Brain did it by itself.
CREATE FUNCTION core_who_did(node uuid, fact bigint) RETURNS uuid LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE up AS (
    SELECT f.node, f.by, (f.body->>'because')::bigint AS because, f.body->>'reason' = 'owner' AND f.by = public.core_worker_account() AS further FROM public.fact f WHERE f.node = $1 AND f.id = $2
    UNION ALL
    SELECT f.node, f.by, (f.body->>'because')::bigint, f.body->>'reason' = 'owner' AND f.by = public.core_worker_account()
      FROM up JOIN public.link l ON l.src = up.node AND l.kind = 6 JOIN public.fact f ON f.node = l.dst AND f.id = up.because WHERE up.further)
  SELECT up.by FROM up WHERE NOT up.further LIMIT 1 $$;
