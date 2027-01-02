-- Names in the hands of a caller: one more name for a Node, and finding a Node by its name. What a name is: nodes/names.sql.
SET ROLE core_owner;

-- * One more name for a Node the caller may change: in their own names, or with `within` in those of a Group they are in. The same a second time is no fault.
-- In the names of a Group only what is in that Group: else the name would lead the others to what they may not see. Under those of «all» everybody finds what they see.
CREATE FUNCTION core_add_name(node uuid, key text, within uuid DEFAULT NULL) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_caller(); place constant uuid := coalesce(within, me); there uuid;
BEGIN
  PERFORM public.core_must(public.core_act_for((SELECT n.kind FROM public.node n WHERE n.id = node)), node);
  IF place <> me THEN PERFORM public.core_must('make', NULL, place); END IF;
  IF public.core_is_brains_name(key) THEN RAISE EXCEPTION 'such a name is the Brain''s own' USING ERRCODE = '22023'; END IF;
  PERFORM 1 FROM public.node n WHERE n.id = core_add_name.node FOR NO KEY UPDATE;          -- whoever moves it to another Group at this moment waits, or is waited for
  IF EXISTS (SELECT 1 FROM public.node g WHERE g.id = place AND g.kind = 'Group' AND g.id <> public.core_all_group())
     AND NOT EXISTS (SELECT 1 FROM public.core_places(ARRAY[node]) p WHERE p."group" = place) THEN
    RAISE EXCEPTION 'it is not in this Group: share it there before it gets a name there' USING ERRCODE = '23514'; END IF;
  PERFORM public.core_lock_name(key, place);
  there := public.core_seen_at(key, place);
  IF there = node THEN RETURN; END IF;
  IF there IS NOT NULL THEN RAISE EXCEPTION 'this name means something else there' USING ERRCODE = '23505'; END IF;      -- one that they do not see is not told of, and is no hindrance
  PERFORM public.core_add_fact(node, 'key.alias', jsonb_build_object('key', key, 'within', nullif(place, me)));
END$$;

-- * The Node of this name, of those the caller sees: in the names of `within`; without it in their own, then in those of their Groups they see, then in those of «all».
-- NULL: there is none. When it means different Nodes in two of their Groups, they say which Group (VX006).
CREATE FUNCTION core_find_name(key text, within uuid DEFAULT NULL) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_caller(); person constant uuid := public.core_person(); found_there uuid; found_at uuid[]; nodes uuid[]; place uuid;
BEGIN
  FOREACH place IN ARRAY CASE WHEN within IS NULL THEN ARRAY[me, person] ELSE ARRAY[within] END LOOP      -- a program has names of its own, and finds its person's too
    found_there := public.core_seen_at(key, place);
    IF found_there IS NOT NULL THEN RETURN found_there; END IF;
  END LOOP;
  IF within IS NOT NULL THEN RETURN NULL; END IF;

  SELECT array_agg(g.place ORDER BY g.place), array_agg(DISTINCT g.id) INTO found_at, nodes
    FROM (SELECT a.id AS place, public.core_seen_at(key, a.id) AS id
            FROM public.core_sees(ARRAY(SELECT i."group" FROM public.core_groups_of(person) i WHERE i."group" <> public.core_all_group())) a) g WHERE g.id IS NOT NULL;
  IF cardinality(nodes) > 1 THEN
    RAISE EXCEPTION 'this name means different things in your Groups: say in which' USING ERRCODE = 'VX006', DETAIL = jsonb_build_object('groups', found_at)::text; END IF;
  RETURN coalesce(nodes[1], public.core_seen_at(key, public.core_all_group()));
END$$;
