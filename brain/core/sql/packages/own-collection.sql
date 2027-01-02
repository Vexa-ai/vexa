-- How does every Group get its own of one Collection in a Package?
--
-- A Package brings one Collection that says "each": true, such as one for notes, and it holds nothing itself. Every Group has its own under the name `box:<that one>`, which
-- stands in the Group: made by whoever first needs it there and may change something there. Nothing goes from one Group's to another's unless somebody shares it.
-- Beside the Groups they work in, every person has one Group for themselves, in which they are alone. What an Automation does for them by their Grant lies there.
SET ROLE core_owner;

-- * The one of the Group I work in. `collection` itself when it is no such one, or I may not see it: then the laws answer. NULL: none yet, only with `make` false.
-- Whoever works by itself files it in the one Group it works in (core_works_in), and so an Automation with somebody's Grant in the one this person has for themselves.
CREATE FUNCTION core_own_collection(collection uuid, make boolean DEFAULT true) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE who public.core_acting := public.core_acting(); granted boolean := coalesce(public.core_grant_lives(who.by_grant), false); whole uuid; person uuid; before uuid; here uuid; own uuid;
BEGIN
  IF who.account IS NULL OR NOT public.core_each_has_one(collection) OR NOT (granted OR public.core_may_see(collection)) THEN RETURN collection; END IF;
  whole := public.core_stands_in(collection);
  person := CASE WHEN granted THEN coalesce(who.acts_for, who.account) ELSE public.core_person() END;
  here := coalesce(public.core_works_in(), public.core_my_group(whole));            -- asked while it is still the caller: an agent is told only of Groups it sees itself
  before := public.core_write_as(person);                                  -- whoever it is for sees it too, and it is theirs to make
  IF public.core_may_see(collection) THEN
    here := coalesce(here, CASE WHEN whole = public.core_all_group() THEN public.core_group_of_their_own(person) END);
    IF here IS NULL THEN RAISE EXCEPTION 'every Group has its own of this Collection, and you work in none that may have one' USING ERRCODE = '23514'; END IF;
    own := public.core_own_collection_in(collection, here, make);
  ELSE own := collection; END IF;
  PERFORM public.core_write_as(before);
  RETURN own;
END$$;

-- * The Group in which something stands that is made into these Collections: the one they stand in. NULL: into none. Collections of two Groups are refused, for it stands in one. One
-- that the caller does not see is answered like one that is not there.
CREATE FUNCTION core_group_of_collections(collections uuid[]) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE groups uuid[];
BEGIN
  PERFORM public.core_must_see(VARIADIC $1);
  groups := ARRAY(SELECT DISTINCT public.core_stands_in(c) FROM unnest($1) c);
  IF cardinality(groups) > 1 THEN RAISE EXCEPTION 'these Collections stand in several Groups, and what is made stands in one' USING ERRCODE = '23514'; END IF;
  RETURN groups[1];
END$$;

-- * Whose own these Nodes are, of those the caller sees. `person`: in whose own Group it stands. `at_group`: else the Group it stands in, when the caller may hear of it.
-- `stands_for`: of a Collection, the one of a Package of which this is the own one; NULL: it is no such one.
-- Decides nothing: it says where what core_access gives stands, as far as core_sees_all lets it be named.
CREATE FUNCTION core_whose_own(nodes uuid[]) RETURNS TABLE (node uuid, person uuid, at_group uuid, stands_for uuid) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  RETURN QUERY
    SELECT n.id, w.person, CASE WHEN w.person IS NULL AND public.core_sees_all(ARRAY[w.at]) THEN w.at END,
           (SELECT o.id FROM public.fact m JOIN public.node o ON o.id::text = substr(m.body->>'key', 5) AND o.kind = 'Collection'
             WHERE n.kind = 'Collection' AND m.node = n.id AND m.source = 'core' AND m.body->>'op' = 'node.create' AND m.body->>'key' LIKE 'box:%')
      FROM public.core_access(nodes) a JOIN public.node n ON n.id = a.id CROSS JOIN LATERAL (
           SELECT s.at, public.core_whose_group(s.at) AS person FROM (SELECT public.core_stands_in(n.id) AS at) s) w;
END$$;

-- ---- Which Collections these are

CREATE FUNCTION core_each_has_one(collection uuid) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN EXISTS (SELECT 1 FROM public.node n WHERE n.id = $1 AND n.kind = 'Collection'
                    AND CASE WHEN public.core_json(n.body)->'each' = 'true' THEN public.core_package_holding(n.id) IS NOT NULL ELSE false END);
END$$;

-- The one that a Group has of it already. NULL: none yet.
CREATE FUNCTION core_own_collection_at(collection uuid, at_group uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.id FROM public.node n WHERE n.id = public.core_node_at('box:' || $1, $2) AND n.kind = 'Collection' AND public.core_stands_in(n.id) = $2 $$;

-- The same, made when there is none yet and `make` says so, by an ordinary write: whoever signs must be able to change something in that Group.
CREATE FUNCTION core_own_collection_in(collection uuid, at_group uuid, make boolean) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE own uuid := public.core_own_collection_at(collection, at_group);
BEGIN
  IF own IS NULL AND make THEN
    own := (SELECT m.id FROM public.core_make_in('box:' || collection, (SELECT (public.core_json(n.body) - 'each')::text FROM public.node n WHERE n.id = collection), at_group) m); END IF;
  RETURN own;
END$$;

-- Whatever files a Node in such a Collection, a person, a Tool or an Automation, files it in the Group's own. It must be there: a wall does not see a Node that the
-- same statement made, so whoever writes has it made in a statement of its own before.
CREATE FUNCTION core_file_in_own() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  NEW.dst := public.core_own_collection(NEW.dst, false);
  IF NEW.dst IS NULL THEN RAISE EXCEPTION 'every Group has its own of this Collection, and yours is not made yet: ask core_own_collection first' USING ERRCODE = '23514'; END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER a_own_collection BEFORE INSERT ON link FOR EACH ROW WHEN (NEW.kind = 5) EXECUTE FUNCTION core_file_in_own();
