-- Who else is there than the one who asks: does something go to strangers, and who takes over a Group from whoever goes. Only yes or no is told of the first, never who the others are.
SET ROLE core_owner;

-- * Those of these Nodes that are in «all», or in a Group where somebody is who has no Right in any of these: there somebody may see them whom this side does not
-- know. Whoever sees the others is in a Group with this side.
CREATE FUNCTION core_with_strangers(nodes uuid[], side uuid[]) RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN QUERY
  WITH place AS MATERIALIZED (SELECT p.node, p."group" FROM public.core_places($1) p WHERE p."group" IN (SELECT public.core_living(ARRAY(SELECT s."group" FROM public.core_places($1) s)))),
       known AS MATERIALIZED (SELECT g FROM unnest($2) g
         UNION ALL SELECT a."group" FROM public.core_all_of(ARRAY(SELECT p."group" FROM place p EXCEPT SELECT unnest($2)), array_remove($2, public.core_all_group())) a)
  SELECT DISTINCT p.node FROM place p WHERE p."group" IS NULL OR p."group" = public.core_all_group() OR NOT EXISTS (SELECT 1 FROM known k WHERE k.g = p."group"); END$$;

-- * Why nobody who works by itself takes this job that waits, with the names of who is in the way, as far as the caller sees them. NULL: nothing is in the way, no job waits here, or the
-- caller does not see it.
CREATE FUNCTION core_why_untaken(node uuid) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN (SELECT public.core_kept_out(n.id, NULL, public.core_stands_in(n.id)) FROM public.node n JOIN public.cursor c ON c.reader = n.id AND c.what = 'job' AND c.value->'asked'->'waits' = 'true'
           WHERE n.id = $1 AND n.ended IS NULL AND public.core_may_see(n.id) AND EXISTS (SELECT 1 FROM public.core_keeps_out(ARRAY[n.id], NULL, public.core_stands_in(n.id))));
END$$;

-- ---- The Groups of whoever goes

-- * The Groups that need another Keeper before this person's Account can end: all it keeps that do not end with it, those that were deleted too, for they may come back. In an erase only those where somebody else may change something,
-- for what becomes of the others erase/erase.sql says.
CREATE FUNCTION core_groups_to_hand_on(person uuid, erase boolean DEFAULT false) RETURNS TABLE ("group" uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH behind AS MATERIALIZED (SELECT * FROM public.core_left_behind($1, $2))
  SELECT * FROM public.core_left_without_keeper(ARRAY(
    SELECT b."group" FROM behind b WHERE b.stays OR NOT $2
    EXCEPT SELECT g FROM unnest(CASE WHEN NOT $2 THEN public.core_groups_that_end_with($1) END) g), ARRAY[$1], ARRAY(SELECT b."group" FROM behind b WHERE b.empty)) $$;

-- * What this person leaves behind: the Groups they keep, and those inside that nobody would keep after them. stays: as in core_their_groups. empty: no person who can act is in it any more.
-- There nobody is left to hold anybody back, so the limits set there go with them (core_limits_go). In an erase only what is theirs alone is emptied: for the rest another Keeper is named.
CREATE FUNCTION core_left_behind(person uuid, erase boolean) RETURNS TABLE ("group" uuid, stays boolean, empty boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE near uuid[]; seen uuid[]; lived uuid[];
BEGIN
  SELECT coalesce(array_agg(t."group") FILTER (WHERE t.stays), '{}'), coalesce(array_agg(t."group") FILTER (WHERE NOT t.stays), '{}') INTO near, seen
    FROM public.core_their_groups($1, ARRAY(SELECT public.core_could_keep($1))) t;
  RETURN QUERY SELECT g, false, true FROM unnest(seen) g;
  near := ARRAY(SELECT public.core_at_stake(near) EXCEPT SELECT unnest(seen));
  WHILE near <> '{}' LOOP       -- one that stays is not empty by that: who could change something there may have ended. Then what stands open inside is looked at too
    lived := ARRAY(SELECT DISTINCT w."group" FROM public.core_who_is_in(near, deleted => true, freed => NULL) w WHERE w.account <> $1 AND public.core_is_person(w.account));
    RETURN QUERY SELECT g, true, NOT $2 AND g <> ALL (lived) FROM unnest(near) g;
    seen := seen || near;
    near := ARRAY(SELECT i FROM public.core_groups_inside(ARRAY(SELECT g FROM unnest(near) g WHERE NOT $2 AND g <> ALL (lived || public.core_all_group()))) i WHERE i <> ALL (seen));
  END LOOP;
END$$;

-- * The Groups that are this person's alone: nobody else could change something there (core_their_groups).
CREATE FUNCTION core_groups_alone(person uuid) RETURNS uuid[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(SELECT t."group" FROM public.core_their_groups($1, ARRAY(SELECT public.core_could_keep($1))) t WHERE NOT t.stays) $$;

-- * The Groups that end with this person's Account: those that are theirs alone. But none that others would miss: one in which, at any depth,
-- stands a Group that stays, or a Node that lies in a Group outside these as well, or by which such a Group is kept.
CREATE FUNCTION core_groups_that_end_with(person uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
DECLARE go uuid[] := public.core_groups_alone(person);
        near constant uuid[] := ARRAY(SELECT n.id FROM public.node n WHERE n.holders <> '{}' AND n.holders && go); missed uuid[];
BEGIN
  LOOP
    missed := ARRAY(WITH place(node, at_group, its_own) AS MATERIALIZED (SELECT * FROM public.core_places(near))
                    SELECT p.at_group FROM place p JOIN public.node n ON n.id = p.node
                     WHERE p.its_own AND p.at_group = ANY (go)
                       AND (n.kind = 'Group' AND n.ended IS NULL AND n.id <> ALL (go) OR EXISTS (SELECT 1 FROM place o WHERE o.node = p.node AND NOT o.its_own AND o.at_group <> ALL (go)))
                    UNION SELECT g FROM unnest(go) g WHERE EXISTS (SELECT 1 FROM public.core_could_keep(g) k WHERE k <> ALL (go)));
    EXIT WHEN missed = '{}';
    go := ARRAY(SELECT g FROM unnest(go) g WHERE g <> ALL (missed));
  END LOOP;
  RETURN go;
END$$;

-- * The Groups to hand on, each with everybody who is in it beside this person, or would be if it were not deleted or limited as a whole. NULL: nobody is.
CREATE FUNCTION core_heirs_of(person uuid, erase boolean DEFAULT false) RETURNS TABLE ("group" uuid, account uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH needs AS MATERIALIZED (SELECT g."group" FROM public.core_groups_to_hand_on($1, $2) g)
  SELECT g."group", w.account FROM needs g LEFT JOIN public.core_who_is_in(ARRAY(SELECT n."group" FROM needs n), deleted => true, freed => NULL) w
    ON w."group" = g."group" AND w.account <> $1 AND public.core_is_person(w.account) $$;

-- * The Groups in which limits stand, and that live on with nobody in them once this person is gone: there the limits go too, for nobody is left to lift them. One that ends with the
-- Account keeps its own: nothing lives in it, and it comes back with its Keeper only.
CREATE FUNCTION core_limits_left_behind(person uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE empty constant uuid[] := ARRAY(SELECT DISTINCT l.dst FROM public.core_limits_in(ARRAY(SELECT b."group" FROM public.core_left_behind($1, false) b WHERE b.empty)) l);
BEGIN RETURN CASE WHEN empty = '{}' THEN empty ELSE ARRAY(SELECT unnest(empty) EXCEPT SELECT unnest(public.core_groups_that_end_with($1))) END; END$$;

-- * The Groups to hand on, each with everybody whom the caller can name there. Not the caller, who ends the Account of somebody else: nobody gives themselves a Right. Nor who would be held
-- back still, by a limit in it that the caller may not lift, or by one further out that nobody could. NULL: there is nobody like that. To the person themselves each Group is told, to
-- anybody else only one that stops the end.
CREATE FUNCTION core_could_be_named(person uuid) RETURNS TABLE ("group" uuid, account uuid) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE at uuid[]; who uuid[]; needs uuid[]; near uuid[]; held uuid[]; freed uuid[]; stays uuid[]; stuck uuid[] := '{}'; me constant uuid := public.core_caller();
BEGIN
  SELECT coalesce(array_agg(h."group"), '{}'), coalesce(array_agg(h.account), '{}') INTO at, who FROM public.core_heirs_of(person) h;
  needs := ARRAY(SELECT DISTINCT unnest(at));
  near := ARRAY(SELECT public.core_limited_near(needs));
  held := ARRAY(SELECT public.core_limited_there(who, near));
  freed := needs || public.core_keeps_for_good(near, needs, ARRAY[person]);
  IF person <> me THEN stuck := public.core_limits_left_behind(person); END IF;
  stays := public.core_not_theirs_to_lift(person, needs || stuck);
  stuck := ARRAY(SELECT unnest(stuck) INTERSECT SELECT unnest(stays));
  RETURN QUERY SELECT n.g, can.a FROM (SELECT unnest(needs) UNION SELECT unnest(stuck)) n(g) LEFT JOIN LATERAL (
    SELECT h.a FROM unnest(at, who) h(g, a) WHERE h.g = n.g AND (person = me OR h.a <> me) AND (h.a <> ALL (held) OR
      (SELECT m.at_most FROM public.core_at_most(ARRAY[h.a], ARRAY[n.g], back => ARRAY(SELECT w."group" FROM public.core_groups_around(ARRAY[n.g]) w),
                                                 freed => CASE WHEN n.g = ANY (stays) THEN array_remove(freed, n.g) ELSE freed END) m) = 3)) can ON true
   WHERE person = me OR n.g = ANY (public.core_all_group() || stuck) OR EXISTS (SELECT 1 FROM unnest(at, who) h(g, a) WHERE h.g = n.g AND h.a IS NOT NULL);
END$$;

-- * What becomes of the Groups somebody keeps when they are gone. kept: where they were given the Right to keep, limits left out: whoever is limited in the whole Brain has a Group of
-- their own all the same. stays: somebody else could change something there, by a Right given to them, their program or a Group they are in.
-- Otherwise it is this person's alone, whoever may see it, and so is each Group inside that nobody else could change. One that stays is followed no further inwards: whoever keeps it
-- then keeps what is open inside, and what is closed has its own Keepers.
-- Could: a limit may be taken away, and a stopped Account opened again. An Automation and a service outside are nobody. «all» stays, always.
CREATE FUNCTION core_their_groups(person uuid, kept uuid[]) RETURNS TABLE ("group" uuid, stays boolean) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
DECLARE near uuid[] := kept; others uuid[]; seen uuid[] := '{}';
BEGIN
  WHILE near <> '{}' LOOP
    others := ARRAY(SELECT could."group" FROM public.core_could_be_in(near, public.core_right_of('change')) could JOIN public.node n ON n.id = could.account
                     WHERE (public.core_kind_of_person(n.kind) OR n.kind = 'Program') AND CASE n.kind WHEN 'Program' THEN n.owner ELSE n.id END IS DISTINCT FROM person)
              || public.core_all_group();
    RETURN QUERY SELECT g, g = ANY (others) FROM unnest(near) g;
    seen := seen || near;
    near := ARRAY(SELECT n.id FROM public.node n WHERE n.kind = 'Group' AND n.holders <> '{}' AND n.id <> ALL (seen)
                     AND n.holders && ARRAY(SELECT g FROM unnest(near) g WHERE g <> ALL (others)));
  END LOOP;
END$$;
