-- The erase. A person erases themselves, for good, and nobody can do it for them.
--   goes     every Node that is theirs alone (what.sql), with all that hangs on it; every Fact they wrote elsewhere, but for those that say what was changed; every link
--            of theirs, their Rights and limits in every Group with them; their sessions, counts, places and answers; the runs that were about them
--   stays    their own Node, empty and ended: {"kind": "Erased"}. The history of others' Nodes names it. Two Facts stand on it: that it ended, and that it was erased
--            what a Node that goes had written on one that stays, in the name of «all»
--            a Node in a Group where somebody else could change something; and the Rights they gave others there, until a Keeper takes them back
--            a Node that stood in their own Group and lies in such a one: it goes once it lies there no more (core_end_unseen), and the Group it stands in with it
--   not      what they wrote into the texts of others' Nodes, and their id in there: it leads to the empty Node
-- It does not begin while a Group with others has no other Keeper: that one is named before.
-- Each of these is a write of its own, so that however much there is, it ends, and one that is cut off goes on where it was:
--   core_stop_first     the Account is stopped, before anybody outside is told: so nothing new is begun between those calls and the erase. It can still be opened again
--   core_erase_begin    from here on there is no way back. Their name goes, and who could see the Groups that are theirs alone sees them no more
--   core_erase_words    what they said on Nodes that stay goes, some hundred words at a time: now nobody sees anything of theirs but what stays
--   core_erase_piece    some hundred of their Nodes, again and again: what is theirs alone goes. Each is judged when its turn comes, and others write in between
--   core_erase_self     all that is left: their Groups and programs, their links, and the word that it is done
--
-- A hundred thousand Nodes may go. So each question is planned with the very ids it is about (force_custom_plan): only then are they looked up, and not gone
-- through from the first to the last for every row.
SET ROLE core_owner;

-- ---- What others call

-- * Stops the Account; or opens it again when the erase did not come to its end after many tries, and then it is due again in a day (ask.sql).
-- A stopped one is ended: core_act_as lets it in as `erase` alone. Refused with `last_keeper` while a Group needs another Keeper:
-- then nothing has happened, and the person can name one. An Account that had ended before (life/ends.sql) is never opened by this.
CREATE FUNCTION core_stop_first(stop boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_must_be('erase'); was_ended bigint; stands record;
BEGIN
  PERFORM public.core_lock_first('[{"kind": 4, "ends": true}]', true);   -- nobody gives or takes a Right while it is looked who else keeps their Groups. Before any row
  SELECT n.ended INTO was_ended FROM public.node n WHERE n.id = me FOR NO KEY UPDATE;
  IF NOT stop AND was_ended IS NULL THEN RETURN; END IF;
  SELECT * INTO stands FROM public.core_erases_open(me);
  IF (stands.due <= now()) IS NOT TRUE THEN RAISE EXCEPTION 'no erase of this Account is due' USING ERRCODE = '23514'; END IF;
  IF NOT stop AND stands.begun THEN RAISE EXCEPTION 'their Nodes go already: there is no way back' USING ERRCODE = '23514', DETAIL = 'begun'; END IF;
  IF stop AND stands.state = 'under_way' THEN RETURN; END IF;
  IF stop THEN
    PERFORM public.core_end_do(me, 'erase');
    PERFORM public.core_add_fact(me, 'erase.stopped');
  ELSE
    IF EXISTS (SELECT 1 FROM public.fact f WHERE f.node = me AND f.id = was_ended AND f.body->>'reason' = 'erase') THEN PERFORM public.core_unend_do(me, 'erase', was_ended); END IF;
    PERFORM public.core_add_fact(me, 'erase.opened');
  END IF;
END$$;

-- * It begins, and goes through to the end. Asked again it changes nothing.
CREATE FUNCTION core_erase_begin() RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_must_be('erase'); stands record; theirs uuid[]; by_itself boolean;
BEGIN
  PERFORM public.core_lock_first('[{"kind": 4, "ends": true}]', true);   -- nobody gets a Right in one of their Groups while it is looked who has one
  SELECT * INTO stands FROM public.core_erases_open(me);
  IF stands.state IS DISTINCT FROM 'under_way' OR stands.due > now() THEN RAISE EXCEPTION 'not asked for, not due, or not stopped first' USING ERRCODE = '23514'; END IF;
  IF stands.begun THEN RETURN; END IF;
  theirs := public.core_groups_that_go(me);
  PERFORM 1 FROM public.node g WHERE g.id = ANY (theirs) ORDER BY g.id FOR UPDATE;
  PERFORM public.core_mark('erase');
  by_itself := public.core_begin_by_itself();                            -- of these texts only their own is the caller's to empty (guard.sql)
  UPDATE public.node n SET body = jsonb_build_object('kind', n.kind)::text, rev = n.rev + 1 WHERE n.id = me OR n.id = ANY (theirs);
  PERFORM public.core_end_by_itself(by_itself);
  -- Who could see these Groups, by a Right there or in the one around, sees them no more: nobody sees what is half gone, and nobody is let in, whoever was asked, for nobody keeps
  -- them. They do not end: what stands in one and lies in a Group of others is reached there as before. The limits go too: nobody is left who
  -- could lift them
  UPDATE public.node n SET closed = true WHERE n.id = ANY (theirs);
  DELETE FROM public.link l WHERE l.dst = ANY (theirs) AND public.core_means(l.kind) = 'right';
  PERFORM public.core_limits_go(theirs);
  UPDATE public.fact f SET before = NULL WHERE f.node = ANY (me || theirs) AND f.before IS NOT NULL;
  PERFORM public.core_unmark('erase');
  PERFORM public.core_add_fact(g, 'erase.emptied') FROM unnest(theirs) g;     -- by this core_end_unseen knows what is left over
  PERFORM public.core_add_fact(me, 'erase.begun', jsonb_build_object('nodes', 0, 'groups', to_jsonb(theirs)));
END$$;

-- * What they said on Nodes that stay goes, the next `most` of it, and as much of what was noted on their own Node; at the first call the runs that were about what goes. True: there is more. How far it is stands in the
-- Fact that it began: it goes on below `said`, and `words` says that all is gone.
CREATE FUNCTION core_erase_words(most int) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
DECLARE me constant uuid := public.core_must_be('erase'); began record; near bigint[]; below bigint; goes uuid[]; own int; more boolean;
BEGIN
  began := public.core_must_have_begun(me);
  IF began.body ? 'words' THEN RETURN false; END IF;
  SELECT coalesce(array_agg(x.id), '{}'), min(x.id) INTO near, below FROM (
    SELECT f.id FROM public.fact f WHERE f.by = ANY (public.core_stand_for(me)) AND f.source NOT IN ('core', 'setting') AND f.node <> me
       AND (NOT began.body ? 'said' OR f.id < (began.body->>'said')::bigint) ORDER BY f.id DESC LIMIT most) x;
  goes := public.core_what_goes(me, ARRAY(SELECT DISTINCT f.node FROM public.fact f WHERE f.id = ANY (near)));       -- what was said there goes with the Node
  PERFORM public.core_mark('erase');
  IF NOT began.body ? 'said' THEN PERFORM public.core_erase_runs(public.core_what_goes(me, public.core_named_in_runs()) || public.core_groups_that_go(me) || me); END IF;
  PERFORM public.core_take_facts(ARRAY(SELECT f.id FROM public.fact f WHERE f.id = ANY (near) AND f.node <> ALL (goes)));
  -- what was noted on their own Node, a line for each Right they ever had. What says how the erase stands is needed until its end
  DELETE FROM public.fact f WHERE f.node = me AND f.id IN (SELECT o.id FROM public.fact o WHERE o.node = me AND NOT (o.source = 'core' AND o.body->>'op' IN ('node.end', 'erase.asked', 'erase.stopped', 'erase.begun')) LIMIT most);
  GET DIAGNOSTICS own = ROW_COUNT;
  more := below IS NOT NULL OR own = most;
  UPDATE public.fact f SET body = f.body || CASE WHEN more THEN jsonb_build_object('said', coalesce(below, 0)) ELSE '{"words": true}' END WHERE f.node = me AND f.id = began.id;
  PERFORM public.core_unmark('erase');
  RETURN more;
END$$;

-- * Goes through the next `most` of the Nodes they own or that are in their Groups, the newest first. What is theirs alone goes.
-- True: there is more. How far it is stands in the Fact that it began: `nodes` went in all, and it goes on below `next`. Programs, Grants and
-- every other Account stay for the end, for others' Nodes and Rights may name them, and so does a Package that is installed.
CREATE FUNCTION core_erase_piece(most int) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
DECLARE me constant uuid := public.core_must_be('erase'); began record; us constant uuid[] := public.core_stand_for(me); theirs constant uuid[] := public.core_groups_that_go(me);
        near uuid[]; goes uuid[] := '{}'; below bigint;
        last_kinds constant text[] := public.core_erase_keeps() || '{Group,User,Account,Identity,Program,Grant,Setup}'::text[];
BEGIN
  began := public.core_must_have_begun(me);
  SELECT coalesce(array_agg(x.id), '{}'), min(x.seq) INTO near, below FROM (
    SELECT n.id, n.seq FROM public.node n
     WHERE n.id IN (SELECT o.id FROM public.node o WHERE o.owner = ANY (us) UNION ALL SELECT o.id FROM public.node o WHERE o.holders <> '{}' AND o.holders && theirs)
       AND (NOT began.body ? 'next' OR n.seq < (began.body->>'next')::bigint) AND n.kind <> ALL (last_kinds)
       AND NOT EXISTS (SELECT 1 FROM public.core_installed() i WHERE i.id = n.id) ORDER BY n.seq DESC LIMIT most) x;
  IF near <> '{}' THEN
    PERFORM public.core_lock_first('[{"kind": 5, "ends": true}]', true);  -- before any row. Nothing is filed until this piece is written
    PERFORM 1 FROM public.node n WHERE n.id = ANY (near) ORDER BY n.id FOR UPDATE;      -- and nobody ties anything to these
    goes := public.core_what_goes(me, near);
    PERFORM public.core_take_away(goes);
  END IF;
  PERFORM public.core_mark('erase');
  PERFORM public.core_erase_runs(goes, began.at);
  UPDATE public.fact f SET body = f.body - 'next' || jsonb_build_object('nodes', began.nodes + cardinality(goes)) || jsonb_strip_nulls(jsonb_build_object('next', below))
   WHERE f.node = me AND f.id = began.id;
  PERFORM public.core_unmark('erase');
  RETURN below IS NOT NULL;
END$$;

-- * Erases what is left.
CREATE FUNCTION core_erase_self() RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
DECLARE me constant uuid := public.core_must_be('erase'); everyone constant uuid := public.core_all_group();
        goes uuid[]; us uuid[]; before int;
BEGIN
  -- Nobody gets a Right, files, installs or is erased meanwhile. So of two who share a Group the second is alone in it by then, and takes it along.
  PERFORM public.core_lock_first('[{"kind": 4, "ends": true}, {"kind": 5, "ends": true}, {"kind": 110}]', true);
  before := (SELECT b.nodes FROM public.core_must_have_begun(me) b);
  -- From here on the guards let this write through: Facts go, and links end with nobody's Right.
  PERFORM public.core_mark('erase');
  goes := public.core_hold_what_goes(me);
  us := goes || me;

  -- ---- The links
  DELETE FROM public.link l WHERE l.src = ANY (us) OR l.dst = ANY (us);

  -- ---- The texts and the Facts. The Fact that ended the Account stays
  UPDATE public.node n SET body = '{"kind": "Erased"}', rev = n.rev + 1, stands = NULL WHERE n.id = me;     -- its text before goes with the Facts, next. It stands nowhere, and keeps no Group
  DELETE FROM public.fact f USING public.node n WHERE n.id = me AND f.node = me AND f.id <> n.ended;
  PERFORM public.core_erase_their_facts(us, me);

  -- ---- What stays loses the name it was made under when that stood in the names of one that goes, a program or a Group: nobody can ask for it any more, and by the next
  -- line it would become one of «all», where two of them may be the same. A second name went with the Facts, above
  UPDATE public.fact f SET body = f.body - 'key' - 'within'
   WHERE f.source = 'core' AND f.body ? 'key' AND coalesce(f.body->>'within', f.by::text) = ANY (goes::text[]);
  -- ---- What stays and names a Node that goes stands in the name of «all»
  UPDATE public.fact f SET by = everyone
   WHERE f.by = ANY (goes) OR (f.by = me AND f.node <> me AND f.source <> 'core');
  UPDATE public.link l SET by = everyone WHERE l.by = ANY (goes);
  UPDATE public.node n SET by = everyone WHERE n.by = ANY (goes) AND n.id <> ALL (goes);
  UPDATE public.node n SET owner = me WHERE n.owner = ANY (goes) AND n.id <> ALL (goes);                     -- what a program of theirs made was theirs

  -- ---- The Nodes, and with them all that hangs on them. Their own stays, so what hangs on that one is taken by hand
  DELETE FROM public.node n WHERE n.id = ANY (goes);
  DELETE FROM public.done d WHERE d.account = me;
  DELETE FROM public.session s WHERE s.account = me;
  DELETE FROM public.usage u WHERE u.node = me;
  DELETE FROM public.cursor c WHERE me IN (c.reader, c.source, c.node);
  DELETE FROM public.pass p WHERE p.account = me;                        -- a login that was ended names nobody, and stays ended
  PERFORM public.core_erase_runs(us);
  PERFORM public.core_unmark('erase');                                   -- the guards hold again

  PERFORM public.core_add_fact(me, 'erase.done', jsonb_build_object('nodes', before + cardinality(goes)));
END$$;

-- * What stood in the own Group of an erased person and lay in one of others stayed for those. Once it lies there no more, it goes, with its Facts and its links: at most so many now, and
-- how many. The Group itself goes when nothing stands in it any more.
CREATE FUNCTION core_end_unseen(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
DECLARE left_over uuid[]; goes uuid[];
BEGIN
  -- A Group without a name, emptied by somebody who is erased. An erase that is under way emptied its Groups too: those are left to it
  left_over := ARRAY(SELECT g.id FROM public.node g
                      WHERE g.kind = 'Group' AND g.body = '{"kind": "Group"}' AND EXISTS (
                        SELECT 1 FROM public.fact f JOIN public.node gone ON gone.id = f."by" AND gone.kind = 'Erased'
                         WHERE f.node = g.id AND f.source = 'core' AND f.body->>'op' = 'erase.emptied'));
  IF left_over = '{}' THEN RETURN 0; END IF;
  PERFORM public.core_lock_first('[{"kind": 5, "ends": true}]', true);   -- the lock of filings, before any row is held
  goes := ARRAY(SELECT x FROM unnest(public.core_go_with(left_over, '{}', NULL)) x WHERE NOT public.core_is_account(x) ORDER BY x LIMIT most);      -- an Account has written elsewhere
  IF cardinality(goes) < most THEN goes := goes || public.core_empty_groups(left_over, goes); END IF;
  IF goes = '{}' THEN RETURN 0; END IF;
  PERFORM public.core_mark('erase');
  PERFORM public.core_erase_their_facts(goes, NULL);
  PERFORM public.core_take_away(goes);                                   -- it takes the mark back
  RETURN cardinality(goes);
END$$;

-- ---- The parts of it

-- Refuses, unless it has begun: then the Fact that says so, and how many Nodes went since.
CREATE FUNCTION core_must_have_begun(person uuid) RETURNS TABLE (id bigint, at timestamptz, nodes int, body jsonb) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.core_erases_open(person) o WHERE o.begun) THEN RAISE EXCEPTION 'it has not begun, or is done already' USING ERRCODE = '23514'; END IF;
  RETURN QUERY SELECT f.id, f.at, (f.body->>'nodes')::int, f.body FROM public.fact f WHERE f.node = person AND f.source = 'core' AND f.body->>'op' = 'erase.begun' ORDER BY f.id DESC LIMIT 1;
END$$;

-- What goes, with each of its rows held, so that a write that would add something to one waits, and then finds it gone. It is worked out again under the locks until
-- nothing new comes.
CREATE FUNCTION core_hold_what_goes(person uuid) RETURNS uuid[] LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE held uuid[] := ARRAY[person]; goes uuid[];
BEGIN
  PERFORM 1 FROM public.node n WHERE n.id = person FOR UPDATE;           -- it waits for a write under way that names them, such as one that makes a Node of theirs
  LOOP
    goes := public.core_what_goes(person);
    goes := goes || public.core_empty_groups(public.core_groups_that_go(person), goes || person);
    EXIT WHEN NOT EXISTS (SELECT 1 FROM unnest(goes) x WHERE x <> ALL (held));
    PERFORM 1 FROM public.node n WHERE n.id = ANY (goes) AND n.id <> ALL (held) ORDER BY n.id FOR UPDATE;
    held := held || goes;
  END LOOP;
  RETURN goes;
END$$;

-- The Facts on Nodes that stay which are of those who go. What they wrote: but what the Brain itself says of a change stays, and so does a Setting: it is a rule of that Node. And,
-- whoever wrote it, a limit for one of them, and a second name in the names of a Node that goes, a program or a Group: it leads nowhere. Each Node that lost some says so: whoever
-- keeps a copy of it reads it again. person: of `us` the one whose own Node stays; NULL: none.
CREATE FUNCTION core_erase_their_facts(us uuid[], person uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE places constant text[] := array_remove(us, person)::text[];
BEGIN
  PERFORM public.core_take_facts(ARRAY(SELECT f.id FROM public.fact f WHERE f.node <> ALL (us)
         AND ((f.by = ANY (us) AND f.source NOT IN ('core', 'setting'))
              OR (f.source = 'setting' AND coalesce(f.body->>'for', '') = ANY (us::text[]))              -- so that the index fact_setting is used
              OR (f.source = 'core' AND f.body ? 'key' AND f.body->>'op' = 'key.alias' AND coalesce(f.body->>'within', f.by::text) = ANY (places)))));
END$$;

-- These Facts go, and each Node that lost some says so, in the name of «all».
CREATE FUNCTION core_take_facts(ids bigint[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
DECLARE lost uuid;
BEGIN
  FOR lost IN WITH gone AS (DELETE FROM public.fact f WHERE f.id = ANY (ids) RETURNING f.node) SELECT DISTINCT g.node FROM gone g LOOP
    PERFORM public.core_add_fact(lost, 'erase.removed');
    UPDATE public.fact f SET by = public.core_all_group() WHERE f.node = lost AND f.by = public.core_caller() AND f.source = 'core' AND f.body->>'op' = 'erase.removed';
  END LOOP;
END$$;
