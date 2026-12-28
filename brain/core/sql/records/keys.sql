-- Only you can create your own id. Every other id is made by the core, or derived from a key in a space you belong to.
-- If a caller could name any id, it could create a node at a person's future identity and take that person over. So the application may
-- not set node.id; these functions do, and a hidden id and a free one are refused the same way.
-- The derivation is in records/ids.sql. A key is kept on the node's create record; an alias and a key proven later are core records too.
-- Each of those records also has a row in node_key, and every lookup by a name reads the rows: none reads a record's history.
SET ROLE core_owner;

-- ---- node_key: every name that leads to a record
-- One row for each key record: space is the owner's id for an own name and the group's id for a shared one; how is 1 made at this name,
-- 2 proven later, 3 an alias. A row is written and removed with its record (the triggers below), so an erase leaves none. Only the
-- functions here read it: no policy, no grant to the application.
CREATE TABLE node_key (
  space uuid NOT NULL,
  key   text COLLATE "C" NOT NULL,        -- byte order: the names that begin with a prefix are one range
  own   boolean NOT NULL,
  node  uuid NOT NULL,
  how   smallint NOT NULL CHECK (how BETWEEN 1 AND 3),
  by    uuid NOT NULL,
  at    timestamptz NOT NULL,
  tx    xid8 NOT NULL                     -- the transaction that wrote it, as its record has it
);
REVOKE ALL ON node_key FROM PUBLIC;
CREATE INDEX node_key_at ON node_key (key, space);                         -- a name in a space, and every name that begins with a text
CREATE UNIQUE INDEX node_key_alias ON node_key (space, key) WHERE how = 3;     -- as fact_key_alias_once
CREATE UNIQUE INDEX node_key_name ON node_key (node) WHERE how < 3;            -- a record has one name of its own: the first

-- The row a key record says; none for any other record.
CREATE FUNCTION core_key_row(f public.fact) RETURNS SETOF public.node_key LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((f.body->>'space')::uuid, f.by), f.body->>'key', NOT f.body ? 'space', f.node,
         (CASE f.body->>'op' WHEN 'node.create' THEN 1 WHEN 'node.key' THEN 2 ELSE 3 END)::smallint, f.by, f.at, f.tx
   WHERE f.source = 'core' AND f.body ? 'key' AND f.body->>'op' IN ('node.create', 'node.key', 'key.alias') $$;

CREATE FUNCTION node_key_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    INSERT INTO public.node_key SELECT r.* FROM public.core_key_row(NEW) r ON CONFLICT DO NOTHING;
  ELSE
    DELETE FROM public.node_key k USING public.core_key_row(OLD) r
     WHERE k.space = r.space AND k.key = r.key AND k.node = r.node AND k.how = r.how;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER node_key_made AFTER INSERT ON fact FOR EACH ROW WHEN (NEW.source = 'core' AND NEW.body ? 'key') EXECUTE FUNCTION node_key_keep();
CREATE TRIGGER node_key_gone AFTER DELETE ON fact FOR EACH ROW WHEN (OLD.source = 'core' AND OLD.body ? 'key') EXECUTE FUNCTION node_key_keep();

-- The node an alias names in space s (o: an owner's own space).
CREATE FUNCTION core_key_alias_at(s uuid, k text, o boolean) RETURNS uuid LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.node FROM public.node_key x WHERE x.space = s AND x.key = k AND x.how = 3 AND x.own = o $$;

-- A record's own name (made at it, or proven later).
CREATE FUNCTION core_key_name_of(n uuid) RETURNS TABLE (key text, space uuid, own boolean) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.key, x.space, x.own FROM public.node_key x WHERE x.node = n AND x.how < 3 $$;

-- ---- Making a node
CREATE FUNCTION core_node_self(body text) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller();
BEGIN
  INSERT INTO public.node (id, body) VALUES (me, body);
  RETURN me;
END$$;

-- a minted id the caller can learn: a plain INSERT with RETURNING cannot read back a node that has no change link yet (the walls)
CREATE FUNCTION core_node_new(body text) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n uuid := public.core_new_id();
BEGIN
  PERFORM public.core_caller();                               -- a caller is known, or this refuses
  INSERT INTO public.node (id, body) VALUES (n, body);
  RETURN n;
END$$;

-- -> (id, created): created false when the caller's node at this key already exists (nothing written)
CREATE FUNCTION core_node_key(key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid := public.core_key_id(key); r uuid; a uuid;
BEGIN
  a := public.core_key_alias_at(me, key, true);              -- an alias in the caller's own space answers first
  IF a IS NOT NULL THEN id := a; created := false; RETURN NEXT; RETURN; END IF;
  PERFORM set_config('core.key', jsonb_build_object('key', key)::text, true);    -- node_rec checks it against the new id
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  PERFORM set_config('core.key', '', true);
  id := k; created := r IS NOT NULL; RETURN NEXT;
END$$;

-- In a group's key space, made and found only by the group's members (or a holder of change on it); anyone else is refused before the
-- row is looked for. The node is the maker's by record and the group's to change: the maker edits it only as a member.
-- -> (id, created): created false when the node at this space key already exists (nothing written)
CREATE FUNCTION core_node_space_key(space uuid, key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid; r uuid; a uuid; may public.core_answer := public.core_may('make', NULL, space, 0);
BEGIN
  IF NOT may.allowed THEN RAISE EXCEPTION '%', may.reason USING ERRCODE = '42501'; END IF;
  a := public.core_key_alias_at(space, key, false);          -- an alias in this key space answers first
  IF a IS NOT NULL THEN id := a; created := false; RETURN NEXT; RETURN; END IF;
  k := public.core_space_key_id(space, key);
  PERFORM set_config('core.key', jsonb_build_object('key', key, 'space', space)::text, true);
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  PERFORM set_config('core.key', '', true);
  IF r IS NOT NULL THEN
    INSERT INTO public.link (src, dst, kind) VALUES (space, k, 3);   -- the group has change; by = the caller, the creator
    PERFORM set_config('core.key_made', k::text, true);                 -- link_sweep: nothing to sweep for this one (access/lost-rights.sql)
    DELETE FROM public.link l WHERE l.src = me AND l.dst = k AND l.kind = 3;   -- and the maker's own change goes: it edits
                                                                        -- through the group, so leaving the group stops it
    PERFORM set_config('core.key_made', '', true);
  END IF;
  id := k; created := r IS NOT NULL; RETURN NEXT;
END$$;

-- ---- Which node a key names
-- A key record on node n: `node.key` (a key made before keys were kept, proven later by its hash) or `key.alias` (a key that now names n).
-- With no space, the key is in its writer's own space, as on a create record. Only the core's own key functions call it.
CREATE FUNCTION core_key_rec(n uuid, op text, key text, space uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF op NOT IN ('node.key', 'key.alias') THEN RAISE EXCEPTION 'not a key record' USING ERRCODE = '22023'; END IF;
  INSERT INTO public.fact (node, body, source) VALUES (n, jsonb_strip_nulls(jsonb_build_object('op', op, 'key', key, 'space', space)), 'core');
END$$;

-- `key` in `space` (NULL: the caller's own) now names n. The caller is the space's owner or a member, and may change n. Refused while another
-- node that has not ended sits at the key's own id; a second alias of the same (space, key) is refused by an index (23505).
CREATE FUNCTION core_key_alias(space uuid, key text, n uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); own boolean := space IS NULL OR space = me; k uuid;
BEGIN
  IF NOT own AND NOT public.core_in_group(me, space) THEN
    RAISE EXCEPTION 'only a member of the group names a key in its key space' USING ERRCODE = '42501';
  END IF;
  IF NOT public.core_may_change(n) THEN RAISE EXCEPTION 'an alias needs change on the node it names' USING ERRCODE = '42501'; END IF;
  k := CASE WHEN own THEN public.core_key_id_of(me, key) ELSE public.core_space_key_id(space, key) END;
  IF k <> n AND EXISTS (SELECT 1 FROM public.node x WHERE x.id = k) THEN
    RAISE EXCEPTION 'another node sits at this key' USING ERRCODE = '23505';
  END IF;
  PERFORM public.core_key_rec(n, 'key.alias', key, CASE WHEN own THEN NULL ELSE space END);
END$$;

-- The node the key names for the caller in one space: the alias first, then the key's own id. Only a node the caller may see; a hidden node
-- and no node answer the same: NULL. own: s is an owner's own space.
CREATE FUNCTION core_key_at(s uuid, key text, own boolean) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT c.x FROM (
    SELECT 1 AS o, public.core_key_alias_at(s, key, own) AS x
    UNION ALL
    SELECT 2, CASE WHEN own THEN public.core_key_id_of(s, key) ELSE public.core_space_key_id(s, key) END) c
  WHERE c.x IS NOT NULL AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = c.x) AND public.core_may_see(c.x)
  ORDER BY c.o LIMIT 1
$$;

-- The caller's own space, then each group it is in, then `last`: the operator's space, and nothing else is accepted there. Two groups
-- that name different nodes: VX005, and the caller uses the id.
CREATE FUNCTION core_key_find(key text, last uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); hit uuid; got uuid; g uuid;
BEGIN
  IF last IS NOT NULL AND last IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'core_key_find: last is the operator''s space or NULL' USING ERRCODE = '42501';
  END IF;
  hit := public.core_key_at(me, key, true);
  IF hit IS NOT NULL THEN RETURN hit; END IF;
  FOR g IN SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1 ORDER BY c.anc LOOP
    got := public.core_key_at(g, key, false);
    IF got IS NOT NULL AND hit IS NOT NULL AND got <> hit THEN
      RAISE EXCEPTION 'key_ambiguous: the key names different nodes in two of your groups' USING ERRCODE = 'VX005';
    END IF;
    hit := coalesce(hit, got);
  END LOOP;
  RETURN coalesce(hit, CASE WHEN last IS NOT NULL THEN public.core_key_at(last, key, true) END);
END$$;

-- The same in one named space s (own: an owner's own space; else a group's). In the caller's own space, the operator's and a group it is in,
-- as above. In any other only the key's own id: an alias says nothing outside the spaces the caller reads.
CREATE FUNCTION core_key_find(key text, s uuid, own boolean) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid;
BEGIN
  IF (own AND s IN (me, public.core_operator())) OR (NOT own AND public.core_in_group(me, s)) THEN RETURN public.core_key_at(s, key, own); END IF;
  k := CASE WHEN own THEN public.core_key_id_of(s, key) ELSE public.core_space_key_id(s, key) END;
  RETURN CASE WHEN EXISTS (SELECT 1 FROM public.node n WHERE n.id = k) AND public.core_may_see(k) THEN k END;
END$$;

-- A key made before keys were kept, presented again and proven by its hash: kept once, on a node the caller may see.
CREATE FUNCTION core_key_learn(key text, space uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid;
BEGIN
  IF space IS NOT NULL AND NOT public.core_in_group(me, space) THEN RETURN false; END IF;
  k := CASE WHEN space IS NULL THEN public.core_key_id_of(me, key) ELSE public.core_space_key_id(space, key) END;
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = k) OR NOT public.core_may_see(k)
     OR EXISTS (SELECT 1 FROM public.core_key_name_of(k)) THEN
    RETURN false;
  END IF;
  PERFORM public.core_key_rec(k, 'node.key', key, space);
  RETURN true;
END$$;

-- How many faults: key records whose key does not derive their node's id, nodes with two key records, and aliases whose key's own id is
-- another node's.
CREATE FUNCTION core_key_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH r AS (
    SELECT f.node, f.body->>'op' AS op, CASE WHEN f.body ? 'space' THEN public.core_space_key_id((f.body->>'space')::uuid, f.body->>'key')
                                             ELSE public.core_key_id_of(f.by, f.body->>'key') END AS k
    FROM public.fact f
    WHERE f.source = 'core' AND ((f.body->>'op' = 'node.create' AND f.body ? 'key') OR f.body->>'op' IN ('node.key', 'key.alias')))
  SELECT (SELECT count(*) FROM r WHERE r.op <> 'key.alias' AND r.k <> r.node)
       + (SELECT count(*) FROM (SELECT r.node FROM r WHERE r.op <> 'key.alias' GROUP BY r.node HAVING count(*) > 1) d)
       + (SELECT count(*) FROM r WHERE r.op = 'key.alias' AND r.k <> r.node AND EXISTS (SELECT 1 FROM public.node x WHERE x.id = r.k))
$$;

-- ---- A made table: node_key against the key records, checked, and rebuilt with the door shut
-- The rows the key records give, of the records whose ids lie from lo to hi (NULL: no bound). Inlined where it is asked (no SET, every
-- name qualified), so the range is read by the key.
CREATE FUNCTION core_node_key_from_facts(lo uuid DEFAULT NULL, hi uuid DEFAULT NULL) RETURNS SETOF public.node_key LANGUAGE sql STABLE AS $$
  (SELECT DISTINCT ON (r.node) r.* FROM public.fact f CROSS JOIN LATERAL public.core_key_row(f) r
    WHERE f.node BETWEEN coalesce(lo, '00000000-0000-0000-0000-000000000000') AND coalesce(hi, 'ffffffff-ffff-ffff-ffff-ffffffffffff') AND f.source = 'core' AND f.body->>'op' IN ('node.create', 'node.key') ORDER BY r.node, f.id)
  UNION ALL
  SELECT r.* FROM public.fact f CROSS JOIN LATERAL public.core_key_row(f) r
   WHERE f.node BETWEEN coalesce(lo, '00000000-0000-0000-0000-000000000000') AND coalesce(hi, 'ffffffff-ffff-ffff-ffff-ffffffffffff') AND f.source = 'core' AND f.body->>'op' = 'key.alias'
$$;
-- How many rows differ: missing, with no record, or saying something else.
CREATE FUNCTION core_node_key_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_node_key_from_facts() r
    FULL JOIN public.node_key k ON (k.node, k.how, k.space, k.key) = (r.node, r.how, r.space, r.key)
   WHERE (k.node, k.how, k.space, k.key, k.own, k.by, k.at, k.tx) IS DISTINCT FROM (r.node, r.how, r.space, r.key, r.own, r.by, r.at, r.tx)
$$;
-- Makes every row again from the key records, 5,000 records at a time in id order so that memory stays bounded. Run by core_made_rebuild
-- alone, with the door shut: nothing else writes meanwhile, so it takes no lock.
CREATE FUNCTION core_node_key_rebuild() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
DECLARE c bigint := 0; i bigint; lo uuid; hi uuid := '00000000-0000-0000-0000-000000000000';
BEGIN
  DELETE FROM public.node_key k WHERE NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = k.node);
  LOOP
    SELECT (array_agg(b.id ORDER BY b.id))[1], (array_agg(b.id ORDER BY b.id DESC))[1] INTO lo, hi
      FROM (SELECT x.id FROM public.node x WHERE x.id > hi ORDER BY x.id LIMIT 5000) b;
    EXIT WHEN hi IS NULL;
    DELETE FROM public.node_key k WHERE k.node BETWEEN lo AND hi;
    INSERT INTO public.node_key SELECT r.* FROM public.core_node_key_from_facts(lo, hi) r;
    GET DIAGNOSTICS i = ROW_COUNT;
    c := c + i;
  END LOOP;
  RETURN c;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_node_self(text), core_node_new(text), core_node_key(text, text), core_node_space_key(uuid, text, text),
  core_key_alias(uuid, text, uuid), core_key_find(text, uuid), core_key_find(text, uuid, boolean), core_key_learn(text, uuid)
 TO core_app;
