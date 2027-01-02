-- An Automation at a Group: is it on, as whom does it run, what sets it off, and why does it stand still?
--
-- It comes with a Package and holds where that holds (in-force.sql). A Keeper of a Group switches it on or off there.
SET ROLE core_owner;

-- ---- What others call

-- * The Automations in force, each at the Group where it is installed; for the Node that a run is `about`, as they are in the Group where it stands, those from around it too. For the
-- Brain's own work alone.
-- `account`: as whom it acts. `scope`: where it works, the Group's own Collection where each has one. `why`: why it does not run.
-- `lies_in`: the one Group in which it lies beside where it stands, if its Package put it into one.
CREATE FUNCTION core_automations_at(about uuid DEFAULT NULL, one uuid DEFAULT NULL)
RETURNS TABLE (id uuid, rev int, by uuid, at timestamptz, body text, at_group uuid, account uuid, scope uuid, why text, package_name text, lies_in uuid)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE everyone CONSTANT uuid := public.core_all_group(); here CONSTANT uuid := public.core_stands_in(about); on_ boolean := public.core_setting('worker_on') = 'true';
BEGIN
  PERFORM public.core_must_be('worker');
  RETURN QUERY
    SELECT DISTINCT ON (n.id) n.id, n.rev, n.by, n.at, n.body, p.at_group, w.works_for, w.scope,
           CASE WHEN NOT on_ THEN 'Automations are switched off for the whole Brain'
                WHEN NOT public.core_automation_on(n.id, w.for_group) THEN 'this Group switched it off'
                WHEN NOT public.core_made_to_run(b.said->>'run_as', p.package) THEN 'it acts as somebody else: its Account was not made for it'
                WHEN p.at_group <> everyone THEN public.core_stands_still(b.said, p.package, p.at_group, w.scope) END,
           (SELECT public.core_json(i.body)->>'name' FROM public.node i WHERE i.id = p.package),
           (SELECT l.dst FROM public.link l WHERE l.src = n.id AND public.core_means(l.kind) = 'lies_in')
      FROM public.core_in_packages() p JOIN public.node g ON g.id = p.at_group AND g.ended IS NULL JOIN public.node n ON n.id = p.node AND n.kind = 'Automation' AND n.ended IS NULL
      CROSS JOIN LATERAL (SELECT public.core_json(n.body) AS said) b
      CROSS JOIN LATERAL (SELECT coalesce(here, p.at_group) AS for_group, public.core_id_of_text(b.said->>'scope') AS says) s
      CROSS JOIN LATERAL (SELECT s.for_group, public.core_id_of_text(b.said->>'run_as') AS works_for,
                                 CASE WHEN s.for_group <> everyone AND public.core_each_has_one(s.says) THEN public.core_own_collection_at(s.says, s.for_group) ELSE s.says END AS scope) w
     WHERE p.owned AND NOT p.gone AND (one IS NULL OR n.id = one) AND (here IS NULL OR p.at_group IN (SELECT a."group" FROM public.core_groups_around(ARRAY[here]) a))
     ORDER BY n.id;
END$$;

-- * A Keeper switches an Automation on or off for their Group, one that comes from around it too. The same again changes nothing.
CREATE FUNCTION core_switch_automation(automation uuid, at_group uuid, runs boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_caller();
BEGIN
  PERFORM public.core_must_keep(at_group);
  IF NOT EXISTS (SELECT 1 FROM public.core_access(ARRAY[automation]) a JOIN public.node n ON n.id = a.id AND n.kind = 'Automation') THEN
    PERFORM public.core_refuse(NULL); END IF;
  IF runs IS NULL THEN RAISE EXCEPTION 'say whether it runs' USING ERRCODE = '22023'; END IF;
  IF public.core_automation_on(automation, at_group) <> runs THEN
    INSERT INTO public.fact (node, body, source) VALUES (at_group, jsonb_build_object('kind', 'automation switched', 'automation', automation, 'runs', runs, 'who', me), 'switch');
  END IF;
END$$;

-- * Of these Nodes, those that are one person's own, their own Node or what stands in the Group they have for themselves, each with their living Grant to this Automation. For the
-- Brain's own work alone: an Automation sees nothing there before it is known by whose Grant it works.
CREATE FUNCTION core_grants_for(automation uuid, nodes uuid[]) RETURNS TABLE (node uuid, "grant" uuid, account uuid, connection text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  PERFORM public.core_must_be('worker');
  RETURN QUERY
    SELECT w.node, g."grant", g.account, g.connection
      FROM (SELECT n.id AS node, CASE WHEN public.core_is_person(n.id) THEN n.id ELSE public.core_whose_group(public.core_stands_in(n.id)) END AS person
              FROM public.node n WHERE n.id = ANY ($2)) w
     CROSS JOIN LATERAL public.core_living_grants(automation => $1, account => w.person, most => 1000) g
     WHERE w.person IS NOT NULL AND g.active;
END$$;

-- ---- What its text says, and whether it may run

-- On, unless a Keeper of this Group switched it off last.
CREATE FUNCTION core_automation_on(automation uuid, at_group uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT f.body->'runs' = 'true' FROM public.fact f WHERE f.node = $2 AND f.body->>'kind' = 'automation switched' AND f.source = 'switch' AND f.body->>'automation' = $1::text
                    ORDER BY f.id DESC LIMIT 1), true) $$;

-- `who` is the Account that the Package brings for its Automations. The Worker reads as this Account before a run is judged, so it is asked before.
CREATE FUNCTION core_made_to_run(who text, package uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.node n WHERE n.id = public.core_id_of_text($1) AND n.kind = 'Identity' AND n.ended IS NULL AND public.core_package_holding(n.id) = $2) $$;

-- What sets it off, one after the other.
CREATE FUNCTION core_triggers(automation jsonb) RETURNS SETOF jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT t FROM jsonb_array_elements(CASE jsonb_typeof($1->'trigger') WHEN 'array' THEN $1->'trigger' ELSE jsonb_build_array(coalesce($1->'trigger', '{}')) END) t $$;

-- Its Steps, one after the other, those that are done when it fails too.
CREATE FUNCTION core_steps(automation jsonb) RETURNS SETOF jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(x->'step', x) FROM jsonb_array_elements(coalesce($1->'steps', '[]') || coalesce($1->'on_fail', '[]')) x $$;

-- Why this Automation does not run at the Group whose own Package brings it, «all» left out; NULL: it runs. Its Account has a Right only in a closed Group that the Package brings, and
-- works where that reaches; a service outside is asked only once a Keeper of the Group let that in.
CREATE FUNCTION core_stands_still(body jsonb, package uuid, at_group uuid, scope uuid) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN coalesce(public.core_not_at_a_group(body), CASE
    WHEN NOT EXISTS (SELECT 1 FROM (SELECT at_group AS id UNION SELECT p."group" FROM public.core_places(ARRAY[scope]) p) g
                      WHERE package IS NOT NULL AND public.core_has(public.core_id_of_text(body->>'run_as'), 'see', g.id, package => core_stands_still.package))
      THEN 'its Account has a Right only in the closed Group its Package brings, and does not work there, or a Keeper limits the Package'
    WHEN NOT public.core_service_is_in(body, at_group) THEN 'it asks a service outside, and no Keeper of this Group has let one in' END);
END$$;

-- Was the Account that goes to services outside let into this Group; true for an Automation that asks none.
CREATE FUNCTION core_service_is_in(automation jsonb, at_group uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN RETURN NOT EXISTS (SELECT 1 FROM public.core_steps($1) st WHERE st->>'op' = 'ask_service')
          OR public.core_has(public.core_broker_account(), 'see', $2); END$$;

-- Why an Automation with this text never runs where a Group's own Package brings it. Whoever made that Group wrote the Package, not a Keeper of «all»: so it works on
-- the Group's Nodes, and goes outside only for a person who agreed to it.
CREATE FUNCTION core_not_at_a_group(body jsonb) RETURNS text LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE t jsonb; st jsonb;
BEGIN
  FOR t IN SELECT x FROM public.core_triggers(body) x LOOP
    IF t->>'fact_kind' = 'hook' THEN RETURN 'a service sets it off: what services send is heard for everyone, not for one Group'; END IF;
    IF t ? 'grant' OR t->'for_each' ? 'grant' THEN RETURN 'it goes through the Nodes of everybody who agreed, not through one Group''s'; END IF;
    IF (t ? 'on' OR t ? 'for_each') AND jsonb_typeof(body->'scope') IS DISTINCT FROM 'string' THEN RETURN 'it does not say in which Collection of the Group it works'; END IF;
  END LOOP;
  FOR st IN SELECT x FROM public.core_steps(body) x LOOP
    IF st->>'op' = 'ask_service' AND coalesce(st->>'as', 'self') IN ('self', body->>'run_as') THEN RETURN 'it asks a service for nobody: at a Group a person agrees to it first'; END IF;
  END LOOP;
  RETURN NULL;
END$$;
