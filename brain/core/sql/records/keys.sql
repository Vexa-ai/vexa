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
INSERT INTO core_setting (key, value) VALUES ('node_key_filled', 'true');      -- a new database has every row from the start

CREATE FUNCTION core_names_filled() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'node_key_filled') $$;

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

-- The node an alias names in space s (o: an owner's own space). Until the fill is done, an alias with no row yet is read from its record.
CREATE FUNCTION core_key_alias_at(s uuid, k text, o boolean) RETURNS uuid LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(
    (SELECT x.node FROM public.node_key x WHERE x.space = s AND x.key = k AND x.how = 3 AND x.own = o),
    (SELECT f.node FROM public.fact f WHERE NOT public.core_names_filled() AND f.source = 'core' AND f.body->>'op' = 'key.alias'
        AND coalesce(f.body->>'space', f.by::text) = s::text AND (f.body ? 'space') <> o AND f.body->>'key' = k)) $$;

-- A record's own name (made at it, or proven later). Until the fill is done, one with no row yet is read from its records.
CREATE FUNCTION core_key_name_of(n uuid) RETURNS TABLE (key text, space uuid, own boolean) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT * FROM (SELECT x.key, x.space, x.own FROM public.node_key x WHERE x.node = n AND x.how < 3) a
  UNION ALL
  (SELECT r.key, r.space, r.own FROM public.fact f CROSS JOIN LATERAL public.core_key_row(f) r
    WHERE NOT public.core_names_filled() AND f.node = n AND f.source = 'core' AND f.body->>'op' IN ('node.create', 'node.key')
    ORDER BY f.id LIMIT 1)
  LIMIT 1 $$;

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
  PERFORM public.core_caller();
  INSERT INTO public.node (id, body) VALUES (n, body);
  RETURN n;
END$$;

-- -> (id, created): created false when the caller's node at this key already exists (nothing written)
CREATE FUNCTION core_node_key(key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE tm boolean := current_setting('core.timing', true) = 'on'; t0 timestamptz := clock_timestamp();   -- its steps timed
        me uuid := public.core_caller(); k uuid := public.core_key_id(key); r uuid; a uuid;
BEGIN
  a := public.core_key_alias_at(me, key, true);              -- an alias in the caller's own space answers first
  IF tm THEN PERFORM public.core_timing_add('core_node_key.alias', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  IF a IS NOT NULL THEN id := a; created := false; RETURN NEXT; RETURN; END IF;
  PERFORM set_config('core.key', jsonb_build_object('key', key)::text, true);    -- node_rec checks it against the new id
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  IF tm THEN PERFORM public.core_timing_add('core_node_key.insert', extract(epoch FROM clock_timestamp() - t0) * 1000); END IF;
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

-- a node's key: its create record's, else its node.key record's; with no space, the owner is the record's by
CREATE FUNCTION core_node_key_of(n uuid, OUT key text, OUT space uuid, OUT own uuid) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.key, CASE WHEN NOT x.own THEN x.space END, CASE WHEN x.own THEN x.space END FROM public.core_key_name_of(n) x
$$;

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

-- ---- node_key against the key records: the rows as the records say them, the difference, its count and its repair
CREATE FUNCTION core_node_key_rebuilt() RETURNS SETOF public.node_key LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  (SELECT DISTINCT ON (r.node) r.* FROM public.fact f CROSS JOIN LATERAL public.core_key_row(f) r
    WHERE f.source = 'core' AND f.body->>'op' IN ('node.create', 'node.key') ORDER BY r.node, f.id)
  UNION ALL
  SELECT r.* FROM public.fact f CROSS JOIN LATERAL public.core_key_row(f) r WHERE f.source = 'core' AND f.body->>'op' = 'key.alias'
$$;
CREATE FUNCTION core_node_key_diff() RETURNS TABLE (node uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.node, k.node),
         CASE WHEN k.node IS NULL THEN 'missing' WHEN r.node IS NULL THEN 'no such record' ELSE 'differs' END
    FROM public.core_node_key_rebuilt() r
    FULL JOIN public.node_key k ON (k.node, k.how, k.space, k.key) = (r.node, r.how, r.space, r.key)
   WHERE (k.node, k.how, k.space, k.key, k.own, k.by, k.at, k.tx) IS DISTINCT FROM (r.node, r.how, r.space, r.key, r.own, r.by, r.at, r.tx)
$$;
-- A row the fill has not made yet is no fault.
CREATE FUNCTION core_node_key_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_node_key_diff() d WHERE d.what <> 'missing' OR public.core_names_filled() $$;
CREATE FUNCTION core_node_key_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  LOCK TABLE public.fact IN SHARE ROW EXCLUSIVE MODE;   -- reads go on, writes wait
  CREATE TEMP TABLE core_node_key_rb ON COMMIT DROP AS SELECT DISTINCT d.node FROM public.core_node_key_diff() d;
  DELETE FROM public.node_key k USING pg_temp.core_node_key_rb d WHERE k.node = d.node;
  INSERT INTO public.node_key SELECT r.* FROM public.core_node_key_rebuilt() r WHERE r.node IN (SELECT d.node FROM pg_temp.core_node_key_rb d);
  SELECT count(*) INTO c FROM pg_temp.core_node_key_rb;
  DROP TABLE pg_temp.core_node_key_rb;
  RETURN c;
END$$;

-- ---- The fill, for a database whose key records are older than node_key
-- Its first call makes its setting, so it runs once the step is in; core_search_drain goes on with it, and {"stop": true} in the setting
-- holds it until core_names_fill_start takes the stop away. It walks the records
-- of fact in their key's order, 5,000 at a time, and writes the rows of the key records among them; the cursor is the setting's value. It
-- holds each key record it reads, so an erase that takes one waits for the row, or the fill finds the record gone. A call that finds
-- nothing left writes node_key_filled.
CREATE FUNCTION core_names_fill_start() RETURNS void LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  UPDATE public.core_setting SET value = value - 'stop' WHERE key = 'node_key_fill' $$;

CREATE FUNCTION core_names_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; i bigint; cur jsonb; ln uuid; li bigint;
BEGIN
  IF NOT public.core_fill_may() THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  IF public.core_names_filled() THEN RETURN 0; END IF;
  INSERT INTO public.core_setting (key, value) VALUES ('node_key_fill', '{}') ON CONFLICT (key) DO NOTHING;   -- the first call begins it
  SELECT s.value INTO cur FROM public.core_setting s WHERE s.key = 'node_key_fill' FOR UPDATE;   -- one call at a time; a stop waits for it
  IF NOT FOUND OR cur->>'stop' = 'true' THEN RETURN 0; END IF;
  ln := coalesce((cur->>'node')::uuid, '00000000-0000-0000-0000-000000000000'); li := coalesce((cur->>'id')::bigint, -1);
  LOOP
    WITH slab AS (SELECT f.node, f.id FROM public.fact f WHERE (f.node, f.id) > (ln, li) ORDER BY f.node, f.id LIMIT 5000),
         held AS (SELECT f AS rec, f.node, f.id FROM public.fact f WHERE (f.node, f.id) IN (SELECT s.node, s.id FROM slab s)
                     AND f.source = 'core' AND f.body ? 'key' FOR SHARE),
         made AS (INSERT INTO public.node_key SELECT r.* FROM (SELECT * FROM held ORDER BY node, id) h CROSS JOIN LATERAL public.core_key_row(h.rec) r
                    ON CONFLICT DO NOTHING RETURNING 1)
    SELECT (SELECT count(*) FROM made), l.node, l.id INTO i, ln, li FROM (SELECT s.node, s.id FROM slab s ORDER BY s.node DESC, s.id DESC LIMIT 1) l;
    IF ln IS NULL THEN   -- nothing left
      DELETE FROM public.core_setting WHERE key = 'node_key_fill';
      INSERT INTO public.core_setting (key, value) VALUES ('node_key_filled', 'true') ON CONFLICT (key) DO NOTHING;
      RETURN c;
    END IF;
    c := c + i;
    UPDATE public.core_setting SET value = jsonb_build_object('node', ln, 'id', li) WHERE key = 'node_key_fill';
    IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
  END LOOP;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_node_self(text), core_node_new(text), core_node_key(text, text), core_node_space_key(uuid, text, text),
  core_key_alias(uuid, text, uuid), core_key_find(text, uuid), core_key_find(text, uuid, boolean), core_key_learn(text, uuid)
 TO core_app;
