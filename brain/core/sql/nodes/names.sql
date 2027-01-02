-- Names that lead to a Node, and how a Node is made.
-- Every id is made by the core, or follows from a name. If a caller could choose one, it could make a Node at a person's future Account and take that person over.
-- A name is kept as a Fact: with the making of the Node, or later as a second name (access/names.sql). `within` says whose name it is; without it, of whoever
-- wrote the Fact. A name is compared only with what the caller sees: one whose Node they do not see is free to them, and nobody tells them of it. So one name may lead to several Nodes in one
-- place; whoever sees more than one gets the one that stands in this place, else the oldest. Only the names that are the Brain's own lead to one each, for nobody else gives them.
SET ROLE core_owner;

-- * The Node under this name in the names of `within`, the caller's own when NULL; of several the oldest. NULL: there is none. It does not ask whether the caller sees it: for the
-- names of the Brain's own. By any other name core_seen_at finds.
CREATE FUNCTION core_node_at(key text, within uuid DEFAULT NULL) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE place uuid := coalesce(within, public.core_caller()); follows uuid := public.core_id_of_key(place, key);
BEGIN
  RETURN coalesce(
    (SELECT f.node FROM public.fact f WHERE f.source = 'core' AND f.body ? 'key' AND f.body->>'key' = core_node_at.key AND coalesce(f.body->>'within', f.by::text) = place::text ORDER BY f.id LIMIT 1),
    (SELECT n.id FROM public.node n WHERE n.id = follows));   -- one that core/move brought from an older Brain: no Fact says its name, but its id still follows from it
END$$;

-- * The Node under this name in the names of `place`, of those the caller sees; of several the one that stands there, for anybody may lay a name under one that only lies
-- there, else the oldest. NULL: there is none, or nobody is there to have names.
CREATE FUNCTION core_seen_at(key text, place uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE follows constant uuid := CASE WHEN place IS NOT NULL THEN public.core_id_of_key(place, key) END;
BEGIN
  RETURN (SELECT x.node FROM (SELECT f.node, f.id FROM public.fact f
                               WHERE f.source = 'core' AND f.body ? 'key' AND f.body->>'key' = core_seen_at.key AND coalesce(f.body->>'within', f.by::text) = place::text
                              UNION ALL SELECT n.id, NULL FROM public.node n WHERE n.id = follows) x
           WHERE public.core_may_see(x.node) ORDER BY public.core_stands_in(x.node) IS NOT DISTINCT FROM place DESC, x.id NULLS LAST LIMIT 1);
END$$;

-- * The id under this name of the Brain's own in the names of `within`, whether the Node is there or not.
CREATE FUNCTION core_id_at(key text, within uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(public.core_node_at($1, $2), public.core_id_of_key($2, $1)) $$;

-- * Is this a name by which the Brain finds what it made itself. Nobody else gives one: not with a Node (core_make_at), not as one more name (core_add_name), not in a Package (packages/install).
-- setup, release: a Package and its versions. box: the Collection a Group has of its own. The other three: the Group somebody has for themselves, and the two in it that the Broker reads.
CREATE FUNCTION core_is_brains_name(key text) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce($1 ~ '^(setup|release|box|account-group|connected-group|tried-group):', false) $$;

-- * Is this a name that a Kind may have.
CREATE FUNCTION core_is_kind_name(name text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$ SELECT coalesce($1 ~ '^[A-Za-z][A-Za-z0-9_]{0,63}$', false) $$;

-- * Makes a Node under a name; it is the caller's. One of that name that they see is given back, and nothing is written. With no name: a Node under a new id, and
-- `within` is the Group where it stands.
-- One that they do not see is not told of, by the id neither: in the names of a Group it is a new one each time. In their own it follows from the name, for there only they wrote one.
-- It always tries to write, at the id of the one that is there too: so the guard of `node` is asked first. Two that make one name at once come one after the other.
-- beside: the Group of the Collections that the same write puts it into (core_group_of_collections). Whether the caller may make something there the guard asks.
CREATE FUNCTION core_make_at(key text, body text, within uuid DEFAULT NULL, beside uuid DEFAULT NULL) RETURNS TABLE (id uuid, rev int, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); place uuid := coalesce(within, me); follows uuid := CASE WHEN key IS NOT NULL THEN public.core_id_of_key(place, key) END;
BEGIN
  IF public.core_is_brains_name(key) THEN RAISE EXCEPTION 'such a name is the Brain''s own' USING ERRCODE = '22023'; END IF;
  IF beside <> nullif(within, me) THEN RAISE EXCEPTION 'the Collection it goes into stands in another Group than this one' USING ERRCODE = '23514'; END IF;
  IF key IS NULL THEN RETURN QUERY SELECT m.id, m.rev, m.created FROM public.core_make_named(NULL, body, NULL, coalesce(beside, nullif(within, me))) m; RETURN; END IF;
  PERFORM public.core_lock_name(key, place);
  id := coalesce(public.core_seen_at(key, place), CASE WHEN NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = place AND n.kind = 'Group' OR n.id = follows) THEN follows END, public.core_new_id());
  SELECT m.rev, m.created INTO rev, created FROM public.core_make_as(id, body, key, nullif(place, me), beside) m;
  RETURN NEXT;
END$$;

-- * Whoever gives this name in this place meanwhile waits until this write is over, and then sees what it made.
CREATE FUNCTION core_lock_name(key text, place uuid) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT pg_advisory_xact_lock(hashtextextended('name:' || $2 || ':' || $1, 0)) $$;

-- * The same under a name of the Brain's own: for its functions alone. Its id follows from the name.
CREATE FUNCTION core_make_named(key text, body text, within uuid DEFAULT NULL, beside uuid DEFAULT NULL) RETURNS TABLE (id uuid, rev int, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); place uuid := coalesce(within, me);
BEGIN
  IF key IS NULL AND within IS NOT NULL THEN RAISE EXCEPTION 'a place without a name' USING ERRCODE = '22023'; END IF;
  id := CASE WHEN key IS NULL THEN public.core_new_id() ELSE public.core_id_at(key, place) END;
  SELECT m.rev, m.created INTO rev, created FROM public.core_make_as(id, body, key, nullif(place, me), beside) m;
  RETURN NEXT;
END$$;

-- * A Node that is made under a name of this Group, and stands there. Said with the Node and not after it: a Kind is asked as it is made. $4: a Group that is closed.
-- One that is there already under the id that follows is given back, and nothing is written. Another of that name, which somebody made there by hand, is not meant.
CREATE FUNCTION core_make_in(key text, body text, at_group uuid, closed boolean DEFAULT false) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  id := public.core_id_of_key(at_group, key);
  created := (SELECT m.created FROM public.core_make_as(id, body, key, at_group, at_group, $4) m);
  RETURN NEXT;
END$$;

-- * Makes an Account: a Node that is its own and wrote itself. Its name stands among those of the Brain's own Account, so the same person is the same Account at
-- every sign-in. With no name: a new one, for a Group, a program, or an address nobody has proved yet. It does not ask who calls.
CREATE FUNCTION core_make_account(key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE worker uuid := public.core_worker_account(); before uuid;
BEGIN
  id := CASE WHEN key IS NULL THEN public.core_new_id() ELSE public.core_id_at(key, worker) END;
  before := public.core_write_as(id);
  created := (SELECT m.created FROM public.core_make_as(id, body, key, worker) m);
  PERFORM public.core_write_as(before);
  RETURN NEXT;
END$$;

-- * The one place where a Node is written that may have a name. `key`: the name it is made under, NULL: none; `within`: whose name that is, NULL: of who signs; $6: a Group that is closed.
-- One that is there already stays as it is.
CREATE FUNCTION core_make_as(id uuid, body text, key text, within uuid, at_group uuid DEFAULT NULL, closed boolean DEFAULT false)
RETURNS TABLE (rev int, created boolean) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM set_config('core.name', CASE WHEN key IS NULL THEN ''
    ELSE jsonb_strip_nulls(jsonb_build_object('node', core_make_as.id, 'key', key, 'within', within))::text END, true);     -- to core_name_made
  INSERT INTO public.node AS n (id, body, stands, closed) VALUES (core_make_as.id, core_make_as.body, at_group, $6)
    ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING n.rev INTO rev;
  created := FOUND;
  PERFORM set_config('core.name', '', true);
  IF NOT created THEN rev := (SELECT n.rev FROM public.node n WHERE n.id = core_make_as.id); END IF;
  RETURN NEXT;
END$$;

-- * For a trigger of `node`: under which name this one is being made. No row: under none.
-- Anybody can set a setting of PostgreSQL, so what is said there counts only for the id that it says: nobody but the Brain knows one before the Node is there.
CREATE FUNCTION core_name_made(node uuid) RETURNS TABLE (key text, within uuid) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE said jsonb := nullif(current_setting('core.name', true), '')::jsonb;
BEGIN
  IF said->>'node' = node::text THEN key := said->>'key'; within := (said->>'within')::uuid; RETURN NEXT; END IF;
END$$;

-- The user core_facts writes the Fact of a new Node, and asks for its name.
GRANT EXECUTE ON FUNCTION core_name_made(uuid) TO core_facts;
