-- What an erase takes. The erase itself: erase.sql.
--
-- A Node goes when it is the person's alone: nobody else could change something in any Group it is in (life/ends.sql). Whoever could only see it loses it. A Node in a Group where others
-- work is of that Group, whoever wrote it, and stays; so does one that stands in the person's own Group and lies in such a one as well.
-- A program counts as its person. An Automation is nobody, and neither is a service outside.
SET ROLE core_owner;

-- All the Nodes that go with this person, but for their Groups (core_empty_groups) and their own Node, which stays empty. among: only of these is it asked; NULL: of all.
CREATE FUNCTION core_what_goes(person uuid, among uuid[] DEFAULT NULL) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN ARRAY(SELECT x FROM unnest(public.core_go_with(public.core_groups_that_go(person), public.core_stand_for(person), among)) x WHERE x <> person
                   UNION SELECT k FROM unnest(public.core_kept_about(person, among)) k); END$$;

-- What an Automation keeps of this person where nobody else could change something, as in the closed Group of its Package: which user of a service they are. It is known by what it
-- says: an Automation made it as itself, and it names this person and no other. No Automation has to take it away first. among: only of these is it asked; NULL: of all.
CREATE FUNCTION core_kept_about(person uuid, among uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
DECLARE near constant uuid[] := ARRAY(
          SELECT n.id FROM public.node a JOIN public.node n ON n.owner = a.id CROSS JOIN LATERAL public.core_json(n.body) said
           WHERE a.kind = 'Identity' AND (among IS NULL OR n.id = ANY (among)) AND n.kind <> ALL (public.core_erase_keeps()) AND n.body LIKE '%' || person || '%'
             AND EXISTS (SELECT 1 FROM jsonb_each_text(said) f WHERE f.value = person::text)
             AND NOT EXISTS (SELECT 1 FROM jsonb_each_text(said) f JOIN public.node o ON o.id = public.core_id_of_text(f.value) WHERE o.kind = 'User' AND o.id <> person));
        shared constant uuid[] := ARRAY(SELECT t."group" FROM public.core_their_groups(person, ARRAY(SELECT p."group" FROM public.core_places(near) p)) t WHERE t.stays);
BEGIN
  RETURN ARRAY(SELECT unnest(near) EXCEPT SELECT p.node FROM public.core_places(near) p WHERE p."group" = ANY (shared));
END$$;

-- Who stands for them: the person and their programs.
CREATE FUNCTION core_stand_for(person uuid) RETURNS uuid[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT $1 || ARRAY(SELECT n.id FROM public.node n WHERE n.kind = 'Program' AND n.owner = $1) $$;

-- The Groups that are this person's alone. Once the erase has begun they are written down in the Fact that says so: nobody has come into one since, and the Rights that
-- told it are gone.
CREATE FUNCTION core_groups_that_go(person uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE begun constant jsonb := (SELECT f.body->'groups' FROM public.fact f WHERE f.node = person AND f.source = 'core' AND f.body->>'op' = 'erase.begun' ORDER BY f.id DESC LIMIT 1);
BEGIN
  IF begun IS NOT NULL THEN RETURN ARRAY(SELECT x::uuid FROM jsonb_array_elements_text(begun) x); END IF;
  RETURN public.core_groups_alone(person);
END$$;

-- The Nodes that are in these Groups and in no other, and the Packages that are installed there. What stands in one of them that was deleted nobody has any more, wherever else it lies:
-- it goes too. among: only of these is it asked; NULL: of all. Left out: every Group, every
-- Account of a person, the Kinds that stay, and a Package that is installed at another Group. An Account goes by where it stands and never by who owns it, for an Automation of
-- others may work by it.
CREATE FUNCTION core_go_with(groups uuid[], us uuid[], among uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
SET plan_cache_mode = force_custom_plan AS $$                             -- there may be a hundred thousand: erase.sql says why
DECLARE near uuid[];
BEGIN
  near := ARRAY(SELECT n.id FROM public.node n WHERE n.holders <> '{}' AND n.holders && groups AND (among IS NULL OR n.id = ANY (among))
                UNION SELECT n.id FROM public.node n WHERE n.owner = ANY (us) AND n.kind NOT IN ('Account', 'Identity') AND (among IS NULL OR n.id = ANY (among))
                UNION SELECT i.id FROM public.core_installed() i WHERE i.at_group = ANY (groups) AND (among IS NULL OR i.id = ANY (among)));
  RETURN ARRAY(
    SELECT n.id FROM public.node n
     WHERE n.id = ANY (near) AND n.id NOT IN (public.core_worker_account(), public.core_broker_account())
       AND n.kind <> ALL ('{Group,User,Erased}'::text[] || public.core_erase_keeps()) AND (n.kind <> 'Program' OR n.owner = ANY (us))
    EXCEPT SELECT p.node FROM public.core_places(near) p WHERE p."group" <> ALL (groups) AND NOT EXISTS (
      SELECT 1 FROM public.core_groups_around(ARRAY[public.core_stands_in(p.node)]) w WHERE w.start = ANY (groups) AND w.steps = 0 AND NOT w.open)
    EXCEPT SELECT i.id FROM public.core_installed() i WHERE i.at_group <> ALL (groups));
END$$;

-- Those of these Groups in which nothing stands but what goes, at any depth. Any other stays around what stays, closed, without its name and with nobody in it: to put that elsewhere could show it to
-- somebody who may not see it.
CREATE FUNCTION core_empty_groups(groups uuid[], goes uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
DECLARE empty uuid[] := groups; full_ones uuid[];
BEGIN
  LOOP
    full_ones := ARRAY(SELECT DISTINCT p."group" FROM public.core_places(ARRAY(
                         SELECT n.id FROM public.node n WHERE n.holders <> '{}' AND n.holders && empty AND n.id <> ALL (goes || empty))) p WHERE stands AND p."group" = ANY (empty));
    EXIT WHEN full_ones = '{}';
    empty := ARRAY(SELECT x FROM unnest(empty) x WHERE x <> ALL (full_ones));
  END LOOP;
  RETURN empty;
END$$;

-- The Kinds whose Nodes stay, as a Package may say of its own. Of which it may not, core_declared_key says.
CREATE FUNCTION core_erase_keeps() RETURNS text[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(SELECT split_part(d.key, ':', 2) FROM public.core_declarations() d WHERE d.key LIKE 'erase.keep:%' AND d.value = 'true') $$;
