-- Groups, as others ask about them: who keeps one, in which one somebody works, and how one is opened or closed. Who else reads what is in one: who-else.sql.
--
-- Who has which Right in a Group is worked out in rules.sql. Here stands what follows from it. «all» is a Group too, and no Group where people know each other.
SET ROLE core_owner;

-- ---- Who keeps a Group

-- * Which of these Nodes have a text that somebody wrote who keeps this Group, or «all», or that a Package brought which is put on there. Such a text may be trusted with more. What
-- an Automation or a job wrote in a Keeper's name is not theirs: the Fact of the write has its cause. A Tool is trusted only as part of a Package: by installing that a Keeper says yes to it.
-- Nothing is said of what the caller does not see.
-- The Right of each who wrote is asked, and not who the Keepers are: of «all» that would be to go through everybody in the Brain.
CREATE FUNCTION core_by_keeper(nodes uuid[], "group" uuid) RETURNS TABLE (node uuid) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY SELECT k.node FROM public.core_seen_by_keeper(ARRAY(SELECT s.id FROM public.core_sees($1) s), $2) k; END$$;

-- * The same of Nodes of which was asked already whether the caller sees them. It asks that of none, so the API may not call it.
-- Decides nothing: it finds who wrote each, and core_word_counts answers.
CREATE FUNCTION core_seen_by_keeper(seen uuid[], "group" uuid) RETURNS TABLE (node uuid) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN QUERY
    WITH written AS MATERIALIZED (                             -- MATERIALIZED: else PostgreSQL may ask of every Node there is whether a Keeper wrote it, and only then look which are meant
      SELECT n.id, n.by FROM unnest($1) a(id) CROSS JOIN LATERAL (SELECT x.id, x.by FROM public.node x WHERE x.id = a.id AND x.kind <> 'Tool' OFFSET 0) n
        CROSS JOIN LATERAL (SELECT f.body FROM public.fact f WHERE f.node = n.id AND f.source = 'core' AND f.body->>'op' IN ('node.create', 'node.edit') ORDER BY f.id DESC LIMIT 1) wrote
       WHERE NOT wrote.body ? 'cause'),
    keepers AS MATERIALIZED (                                  -- asked once for each, however much they wrote
      SELECT who.by FROM (SELECT DISTINCT w.by FROM written w OFFSET 0) who
       WHERE public.core_word_counts(who.by, $2))
    SELECT w.id FROM written w JOIN keepers k ON k.by = w.by WHERE public.core_sees_all(ARRAY[$2])
    UNION                                                      -- only an install changes that text, and a Keeper said yes to it, whoever keeps the Group today
    SELECT a.id FROM unnest($1) a(id) JOIN public.core_installed() i ON i.id = public.core_package_holding(a.id) AND NOT i.gone
     WHERE i.at_group IN ($2, public.core_all_group()) AND public.core_sees_all(ARRAY[$2]);
END$$;

-- ---- In which one somebody works

-- * The Group the caller works in. The one they said, when they may work there; for a program else the one its person chose for it; else the only one there is; NULL: none.
-- In several they say which. above: only this one and those in it.
CREATE FUNCTION core_my_group(above uuid DEFAULT NULL) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE acts public.core_acting := public.core_acting(); chosen uuid; mine uuid[]; me uuid := public.core_done_for();
BEGIN
  IF acts.at_group IS NOT NULL THEN
    IF NOT public.core_has(me, 'make', NULL, acts.at_group) THEN PERFORM public.core_must('make', NULL, acts.at_group); END IF;
    IF public.core_may_work_in(me, ARRAY[acts.at_group], above) = '{}' THEN RAISE EXCEPTION 'this Group does not stand in that one' USING ERRCODE = '23514'; END IF;
    RETURN acts.at_group;
  END IF;
  chosen := public.core_program_group(coalesce(acts.program, (public.core_said()).account), me);      -- who came: the person may sign by now. NULL for whoever is no program
  IF public.core_may_work_in(me, ARRAY[chosen], above) <> '{}' THEN RETURN chosen; END IF;
  mine := public.core_my_groups(above);
  IF cardinality(mine) > 1 THEN
    RAISE EXCEPTION 'you are in several Groups: say which' USING ERRCODE = 'VX006', DETAIL = jsonb_build_object('groups', mine)::text; END IF;
  RETURN mine[1];
END$$;

-- * The Groups the caller may say they work in: the lowest where one stands in the other. Not «all», and not those a person has for themselves, in which they are alone.
-- Only where they, or a Group they are in, were given a Right: it reaches the open Groups inside too, and whoever was let into a company would have to say each time in which
-- of its departments they work. Of several, not those made only to share something: there one is told of it, and makes nothing. Whoever wants to make something there says so.
CREATE FUNCTION core_my_groups(above uuid DEFAULT NULL) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_person(); mine uuid[]; shared uuid[]; own constant uuid[] := (SELECT ARRAY[b.for_good, b.tried] FROM public.core_groups_for_broker(me) b);
BEGIN
  IF public.core_is_person(me) AND public.core_package_holding(above) IS NOT NULL THEN RETURN '{}'; END IF;          -- what a Package brought is no place for people, with all that stands in it
  mine := public.core_may_work_in(me, ARRAY(SELECT g."group" FROM public.core_is_in(me) g WHERE g."group" <> public.core_all_group() AND (g."group" = ANY (own)) IS NOT TRUE
                                               AND public.core_whose_group(g."group") IS NULL), above);      -- nor that of an agent of theirs
  mine := ARRAY(SELECT g FROM unnest(mine) g EXCEPT SELECT w."group" FROM public.core_groups_around(mine) w WHERE w.steps > 0 ORDER BY 1);
  shared := public.core_only_to_share(mine);
  RETURN CASE WHEN mine <@ shared THEN mine ELSE ARRAY(SELECT g FROM unnest(mine) g WHERE g <> ALL (shared) ORDER BY 1) END;
END$$;

-- In which of these Groups this one works. Only of those the caller sees: an agent hears of no other Group of its person's. above: only when it is this one, or stands in it.
CREATE FUNCTION core_may_work_in(who uuid, groups uuid[], above uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN ARRAY(SELECT w FROM public.core_works_there($1, ARRAY(SELECT s.id FROM public.core_sees($2) s)) w
                WHERE $3 IS NULL OR EXISTS (SELECT 1 FROM public.core_groups_around(ARRAY[w]) a WHERE a."group" = $3));
END$$;

-- * The Package that brought a Node, one that was taken away too: it is installed at a Group this Node is in, and lists it. NULL: none did.
CREATE FUNCTION core_package_holding(node uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  -- What it brought and did not take away is filed in it, by an install alone (core_only_by_install), and that is found by an index. The long texts are asked only where nothing is filed
  RETURN coalesce((SELECT x.id FROM public.link filed JOIN public.core_installed() x ON x.id = filed.dst WHERE filed.src = $1 AND filed.kind = 5 LIMIT 1),
         (SELECT i.id FROM public.core_places(ARRAY[$1]) place CROSS JOIN LATERAL (SELECT x.id FROM public.core_installed() x WHERE x.at_group = place."group" OFFSET 0) i JOIN public.node p ON p.id = i.id
           WHERE CASE WHEN position($1::text IN p.body) > 0 THEN public.core_json(p.body)->'owns' ? $1::text ELSE false END LIMIT 1));      -- position first: the body of a Package is long, and dear to take apart
END$$;

-- Did a Right of this person in this very Group end after this moment: it was taken from them, they gave it up, or it ran out. Each end is two Facts with one number, lid: on the person, and
-- on the Group (nodes/facts.sql).
CREATE FUNCTION core_went_since(person uuid, "group" uuid, moment bigint) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.fact f JOIN public.fact there ON there.node = $2 AND there.source = 'core' AND there.seq > $3 AND there.body->>'side' = 'dst' AND there.body->>'lid' = f.body->>'lid'
                  WHERE f.node = $1 AND f.source = 'core' AND f.seq > $3 AND f.body->>'side' = 'src' AND CASE WHEN f.body ? 'side' THEN public.core_means((f.body->>'kind')::smallint) = 'right' END
                    AND (f.body->>'op' = 'link.remove' OR f.body ? 'lapsed')) $$;

-- ---- A Group is opened or closed

-- * Closes this Group, or opens it: from then on whoever has a Right in the one around it has it here too, for what was written before as well. Who may is asked first, so that one
-- who may not learns nothing of how it stands.
CREATE FUNCTION core_close_group("group" uuid, closed boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  IF $2 IS NULL THEN RAISE EXCEPTION 'closed is yes or no' USING ERRCODE = '22023'; END IF;
  PERFORM public.core_must('decide', $1);
  UPDATE public.node SET closed = $2 WHERE id = $1 AND kind = 'Group' AND closed <> $2;
  IF FOUND THEN PERFORM public.core_add_fact($1, CASE WHEN $2 THEN 'group.close' ELSE 'group.open' END); END IF;
END$$;

-- ---- Every Account

-- * Every Account that lives, by its id, but for those as whom only the Automations of a Package act. For what the Brain does for each one.
CREATE FUNCTION core_accounts(after uuid DEFAULT NULL, most int DEFAULT 100) RETURNS TABLE (account uuid) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_comes_by('worker') <> 'yes' THEN PERFORM public.core_must_be('brain_keeper'); END IF;
  RETURN QUERY SELECT n.id FROM public.node n WHERE public.core_kind_of_account(n.kind) AND n.kind <> 'Identity' AND (after IS NULL OR n.id > after) AND n.ended IS NULL
                ORDER BY n.id LIMIT least(greatest(most, 1), 1000);
END$$;
