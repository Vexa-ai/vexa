-- How the rules are asked before a write, and how a no is told. It decides nothing: may they, rules.sql says, here and at the write alike.
-- Why not is told only to whoever sees what they asked about.
SET ROLE core_owner;

-- * Refuses, unless the caller may do this. The words are those of core_may.
CREATE FUNCTION core_must(act text, what uuid, "to" uuid DEFAULT NULL) RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN PERFORM public.core_refuse(public.core_may($1, $2, $3), VARIADIC array_remove(ARRAY[$2, $3], NULL)); END$$;

-- * Ends a link by hand. False: it is not there, or the caller may not end it and may not hear that it is there. It asks the rules and not who sees the link: whoever keeps where a
-- Node stands takes it back also out of a Group they see no more.
CREATE FUNCTION core_end_link(src uuid, dst uuid, kind int) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE l public.link;
BEGIN
  SELECT x.* INTO l FROM public.link x WHERE x.src = core_end_link.src AND x.dst = core_end_link.dst AND x.kind = core_end_link.kind;
  IF NOT FOUND OR public.core_may_link(l, true) <> 'yes' AND NOT public.core_sees_all(ARRAY[src, dst]) THEN RETURN false; END IF;
  DELETE FROM public.link x WHERE x.src = core_end_link.src AND x.dst = core_end_link.dst AND x.kind = core_end_link.kind;      -- a no that they may hear the guard says (guard-rights.sql)
  RETURN FOUND;
END$$;

-- * Whoever comes by this key, or a Keeper of the whole Brain; anybody else is refused. The Worker and the sign-in are one Account, and told apart by their keys. Gives the caller.
CREATE FUNCTION core_must_be(who text) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF who = 'brain_keeper' THEN PERFORM public.core_must('decide', public.core_all_group()); ELSE PERFORM public.core_refuse(public.core_comes_by(who)); END IF;
  RETURN (public.core_acting()).account;
END$$;

-- * A Setting that opens something: on only when it says so plainly.
CREATE FUNCTION core_switched_on(key text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(public.core_setting($1) = 'true', false) $$;

-- ---- How it is refused

-- * Whoever sees all of it hears why (VX004); for anybody else it is not there (42501), in the same words whether it is or not. 'yes' passes.
-- Whose Right to it ended is told when: they know that they had one. With nothing named, the door itself is not for them, or what they asked for is not there: 42501, and why is
-- said, for it tells of nothing. No other function raises one of these two codes, and why comes from rules.sql. An answer may begin with a word for programs, `sign_in_again: …`: it goes
-- into the DETAIL, and whoever hears it knows what it is about.
CREATE FUNCTION core_refuse(why text, VARIADIC about uuid[] DEFAULT '{}') RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE ended timestamptz; detail text; word constant text := substring(why FROM '^([a-z]+(?:_[a-z]+)+): ');
BEGIN
  IF why IS NOT DISTINCT FROM 'yes' THEN RETURN; END IF;
  IF cardinality(about) = 0 AND word IS NULL THEN
    RAISE EXCEPTION '%', coalesce(why, 'no such thing, or not for you to see') USING ERRCODE = '42501'; END IF;
  ended := (SELECT max(public.core_right_ended(n)) FROM unnest(about) n WHERE n IS NOT NULL);
  detail := CASE WHEN ended IS NULL THEN '' ELSE jsonb_build_object('right_ended', ended)::text END;
  IF NOT public.core_sees_all(about) THEN
    RAISE EXCEPTION 'no such thing, or not for you to see' USING ERRCODE = '42501', DETAIL = detail; END IF;
  RAISE EXCEPTION '%', coalesce(substr(why, length(word) + 3), why, 'this could not be decided') USING ERRCODE = 'VX004', DETAIL = coalesce(word, detail);
END$$;

-- * The words for what core_keeps_out keeps out, with the names of whoever would see it and has no Right in the one Group, as far as the caller sees them. "group": another one than the
-- caller works in.
CREATE FUNCTION core_kept_out(node uuid, "to" uuid DEFAULT NULL, "group" uuid DEFAULT public.core_works_in()) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE who constant uuid[] := ARRAY(SELECT s.account FROM public.core_who_sees(ARRAY[$1]) s UNION SELECT i.account FROM public.core_who_is_in(ARRAY[$2]) i EXCEPT SELECT i.account FROM public.core_who_is_in(ARRAY[$3]) i);
BEGIN RETURN 'somebody would see it who may not: into a Site only a person writes, by their own hand, and who works by itself writes only what nobody sees outside its one Group' || coalesce(': ' || (
  SELECT string_agg(coalesce(public.core_json(n.body)->>'name', n.id::text), ', ' ORDER BY n.id) FROM public.core_sees(who) s JOIN public.node n ON n.id = s.id AND n.kind <> 'Program'), ''); END$$;

-- ---- What others ask

-- * The caller, when they are a person who does it themselves. A program, a job or an Automation says no yes for anybody.
CREATE FUNCTION core_by_hand() RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := (public.core_acting()).account;
BEGIN
  PERFORM public.core_refuse(public.core_themselves(me, with_key => true));
  RETURN me;
END$$;

-- * Refuses, unless the caller sees each of these. What is NULL is not there. In the same words whether it is there or not.
CREATE FUNCTION core_must_see(VARIADIC nodes uuid[]) RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF EXISTS (SELECT unnest(nodes) EXCEPT SELECT s.id FROM public.core_sees(nodes) s) THEN PERFORM public.core_refuse(NULL); END IF;
END$$;

-- * Refuses, unless the caller keeps the Group this Node is, or stands in; for what stands in none, «all». looks: they change nothing, so their key is not asked.
CREATE FUNCTION core_must_keep(node uuid, looks boolean DEFAULT false) RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE at_group constant uuid := coalesce((SELECT g.id FROM public.node g WHERE g.id = node AND g.kind = 'Group'),
                                           (SELECT p."group" FROM public.core_places(ARRAY[core_must_keep.node]) p WHERE stands), public.core_all_group());
BEGIN
  IF public.core_is_node(node) IS NOT TRUE THEN PERFORM public.core_refuse(NULL); END IF;
  IF looks THEN PERFORM public.core_refuse(public.core_may_look(at_group), node); ELSE PERFORM public.core_refuse(public.core_may('decide', at_group), node); END IF;
END$$;

-- * Whose Settings hold for a Node. A Group and an Account have their own. For any other Node those of the Group it stands in hold, and in the Group somebody has for
-- themselves their own: they set them at their Account. NULL, the whole Brain, when it stands nowhere.
CREATE FUNCTION core_setting_place(node uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN (
    SELECT CASE WHEN n.kind = 'Group' OR public.core_kind_of_account(n.kind) THEN n.id
                ELSE (SELECT coalesce(public.core_whose_group(here), here) FROM public.core_stands_in(n.id) here) END
      FROM public.node n WHERE n.id = $1);
END$$;

-- * Where one looks, one after the other: this very Group or Account, the Groups around it, «all» at last. For an Account these are the Groups it was given a Right in, a program's
-- person too, and the Groups around those; not the ones further inside, where it may do something only because they are open. The nearest is the one that stands deepest; of two
-- equally deep the one with the lower id. What is set outside a closed Group holds in it too, so the way does not end at one. access/rules.sql says all of it, and asks for no
-- Setting itself. Most is asked for the whole Brain, and then no way is looked for.
CREATE FUNCTION core_places_of(at uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE everybody constant uuid := public.core_all_group(); its uuid[];
BEGIN
  IF $1 IS NULL OR $1 = everybody THEN RETURN ARRAY[everybody]; END IF;
  its := ARRAY(SELECT g."group" FROM unnest(public.core_with_its_person($1)) w(id) CROSS JOIN LATERAL public.core_is_in(w.id) g WHERE public.core_is_account($1));      -- of a Group: none
  RETURN $1 || ARRAY(SELECT w."group" FROM (SELECT a."group", max(a.steps) OVER (PARTITION BY a.start) - a.steps AS depth FROM public.core_groups_around($1 || its) a) w
                      WHERE w."group" NOT IN ($1, everybody) GROUP BY w."group" ORDER BY max(w.depth) DESC, w."group") || everybody;
END$$;
