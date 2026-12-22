-- deploy/migrations/39.sql · step 38 -> 39 (core/sql/51-key-records.sql; 07-record.sql, 23-own-ids.sql and 37-space-keys.sql
-- re-bodied): keys across spaces. Two partial unique indexes on fact, nine functions, four bodies replaced; no table and no
-- column, and nothing rewritten. Code of step 19 on runs on it: a keyed create still answers (id, created), and core_key_id keeps
-- its answer. Undo: the four old bodies, then DROP the nine functions and the two indexes.
-- from_sql: d6b76f0af6844a15
-- compat_min: 19
SET ROLE core_owner;

-- the one derivation, for a named owner (node_rec's stamp, the alias and find functions); core_key_id is the caller's case
CREATE FUNCTION core_key_id_of(owner uuid, key text) RETURNS uuid LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE h bytea;
BEGIN
  IF owner IS NULL THEN RAISE EXCEPTION 'an owner is a node id' USING ERRCODE = '22023'; END IF;
  IF key IS NULL OR length(key) = 0 OR length(key) > 200 THEN RAISE EXCEPTION 'a key is 1 to 200 characters' USING ERRCODE = '22023'; END IF;
  h := substring(sha256(convert_to('4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12:' || owner::text || ':' || key, 'UTF8')) from 1 for 16);
  h := set_byte(h, 6, (get_byte(h, 6) & 15) | 128);     -- version 8
  h := set_byte(h, 8, (get_byte(h, 8) & 63) | 128);     -- variant 10
  RETURN encode(h, 'hex')::uuid;
END$$;
CREATE OR REPLACE FUNCTION core_key_id(key text) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS
  $$ SELECT public.core_key_id_of(public.core_caller(), key) $$;        -- definer, as core_node_key: core_key_id_of stays off core_app

CREATE OR REPLACE FUNCTION core_node_key(key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid := public.core_key_id(key); r uuid; a uuid;
BEGIN
  SELECT f.node INTO a FROM public.fact f                    -- an alias in the caller's own space answers first (fact_key_alias_once)
   WHERE f.source = 'core' AND f.body->>'op' = 'key.alias' AND coalesce(f.body->>'space', f.by::text) = me::text
     AND NOT f.body ? 'space' AND f.body->>'key' = key;
  IF a IS NOT NULL THEN id := a; created := false; RETURN NEXT; RETURN; END IF;
  PERFORM set_config('core.key', jsonb_build_object('key', key)::text, true);    -- node_rec checks it against the new id
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  PERFORM set_config('core.key', '', true);
  id := k; created := r IS NOT NULL; RETURN NEXT;
END$$;

CREATE OR REPLACE FUNCTION core_node_space_key(space uuid, key text, body text) RETURNS TABLE (id uuid, created boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid; r uuid; a uuid;
BEGIN
  IF NOT public.core_in_group(me, space) THEN
    RAISE EXCEPTION 'only a member of the group writes a node in its key space' USING ERRCODE = '42501';
  END IF;
  SELECT f.node INTO a FROM public.fact f                    -- an alias in this key space answers first (fact_key_alias_once)
   WHERE f.source = 'core' AND f.body->>'op' = 'key.alias' AND coalesce(f.body->>'space', f.by::text) = space::text
     AND f.body ? 'space' AND f.body->>'key' = key;
  IF a IS NOT NULL THEN id := a; created := false; RETURN NEXT; RETURN; END IF;
  k := public.core_space_key_id(space, key);
  PERFORM set_config('core.key', jsonb_build_object('key', key, 'space', space)::text, true);
  INSERT INTO public.node (id, body) VALUES (k, body) ON CONFLICT ON CONSTRAINT node_pkey DO NOTHING RETURNING node.id INTO r;
  PERFORM set_config('core.key', '', true);
  IF r IS NOT NULL THEN
    INSERT INTO public.link (src, dst, kind) VALUES (space, k, 3);   -- the group has change; by = the caller, the creator
    DELETE FROM public.link l WHERE l.src = me AND l.dst = k AND l.kind = 3;   -- and the maker's own change goes: it edits
                                                                        -- through the group, so leaving the group stops it
  END IF;
  id := k; created := r IS NOT NULL; RETURN NEXT;
END$$;

-- a key record on node n: `node.key` (a key made before keys were kept, proven later by its hash) or `key.alias` (a key that now
-- names n). With no space, the key is in its writer's own space (the record's by), as on node.create. Only the core's own key
-- functions call it (51-key-records.sql); core_app has no EXECUTE.
CREATE FUNCTION core_key_rec(n uuid, op text, key text, space uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF op NOT IN ('node.key', 'key.alias') THEN RAISE EXCEPTION 'not a key record' USING ERRCODE = '22023'; END IF;
  INSERT INTO public.fact (node, body, source) VALUES (n, jsonb_strip_nulls(jsonb_build_object('op', op, 'key', key, 'space', space)), 'core');
END$$;
REVOKE ALL ON FUNCTION core_key_rec(uuid, text, text, uuid) FROM PUBLIC;

CREATE UNIQUE INDEX fact_key_alias_once ON fact ((coalesce(body->>'space', by::text)), (body->>'key'))
  WHERE source = 'core' AND body->>'op' = 'key.alias';                -- one (space, key) names one node by alias
CREATE UNIQUE INDEX fact_node_key_once ON fact (node) WHERE source = 'core' AND body->>'op' = 'node.key';   -- found again once
GRANT EXECUTE ON FUNCTION core_key_id_of(uuid, text), core_space_key_id(uuid, text) TO core_rec;   -- node_rec's stamp check

-- key in space (NULL: the caller's own) now names n. The caller is the space's owner or a member (core_in_group, as
-- core_node_space_key) and may change n. Refused while another node sits at the key's own id (from the end step on: one
-- with no end); a second alias of the same (space, key) is refused by fact_key_alias_once (23505).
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

-- the node key names for the caller in space s (own: s is an owner's own space): the alias first, then the key's own id; only a
-- node the caller may see (a hidden node and no node answer the same: NULL)
CREATE FUNCTION core_key_at(s uuid, key text, own boolean) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT c.x FROM (
    SELECT 1 AS o, (SELECT f.node FROM public.fact f WHERE f.source = 'core' AND f.body->>'op' = 'key.alias' AND f.body->>'key' = key
                      AND coalesce(f.body->>'space', f.by::text) = s::text AND (f.body ? 'space') <> own) AS x
    UNION ALL
    SELECT 2, CASE WHEN own THEN public.core_key_id_of(s, key) ELSE public.core_space_key_id(s, key) END) c
  WHERE c.x IS NOT NULL AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = c.x) AND public.core_may_see(c.x)
  ORDER BY c.o LIMIT 1
$$;

-- the caller's own space, then each group it is in (closure kind 1, as core_search reads keys), then `last`. Two groups that name
-- different nodes: VX005 (the API's 409 key_ambiguous), and the caller uses the id.
CREATE FUNCTION core_key_find(key text, last uuid) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); hit uuid := public.core_key_at(me, key, true); got uuid; g uuid;
BEGIN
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

-- the node key names for the caller in one space s, as a read names it (get_node's of or space): own, s is an owner's own space;
-- else a group's key space. In the caller's own space, the operator's and a group it is in, as core_key_find(key, last) walks
-- them: core_key_at, the alias first. In any other space only the key's own id, so an alias says nothing outside the spaces the
-- caller reads. Only a node the caller may see answers; a hidden node and no node answer the same: NULL.
CREATE FUNCTION core_key_find(key text, s uuid, own boolean) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid;
BEGIN
  IF (own AND s IN (me, public.core_operator())) OR (NOT own AND public.core_in_group(me, s)) THEN RETURN public.core_key_at(s, key, own); END IF;
  k := CASE WHEN own THEN public.core_key_id_of(s, key) ELSE public.core_space_key_id(s, key) END;
  RETURN CASE WHEN EXISTS (SELECT 1 FROM public.node n WHERE n.id = k) AND public.core_may_see(k) THEN k END;
END$$;

-- a key made before keys were kept, presented again and proven by its hash: kept once, on a node the caller may see
CREATE FUNCTION core_key_learn(key text, space uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); k uuid;
BEGIN
  IF space IS NOT NULL AND NOT public.core_in_group(me, space) THEN RETURN false; END IF;
  k := CASE WHEN space IS NULL THEN public.core_key_id_of(me, key) ELSE public.core_space_key_id(space, key) END;
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = k) OR NOT public.core_may_see(k)
     OR EXISTS (SELECT 1 FROM public.fact f WHERE f.node = k AND f.source = 'core'
                  AND ((f.body->>'op' = 'node.create' AND f.body ? 'key') OR f.body->>'op' = 'node.key')) THEN
    RETURN false;
  END IF;
  PERFORM public.core_key_rec(k, 'node.key', key, space);
  RETURN true;
END$$;

-- a node's key: its create record's, else its node.key record's; with no space, the owner is the record's by
CREATE FUNCTION core_node_key_of(n uuid, OUT key text, OUT space uuid, OUT own uuid) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.body->>'key', (f.body->>'space')::uuid, CASE WHEN f.body ? 'space' THEN NULL ELSE f.by END
  FROM public.fact f WHERE f.node = n AND f.source = 'core'
    AND ((f.body->>'op' = 'node.create' AND f.body ? 'key') OR f.body->>'op' = 'node.key')
  ORDER BY f.id LIMIT 1
$$;

-- verify (28-verify.sql runs every core_*check): key records whose key does not derive their node's id, nodes with two key
-- records, and aliases whose key's own id is another node's. The end step adds "with no end" to the last count.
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

REVOKE ALL ON FUNCTION core_key_alias(uuid, text, uuid), core_key_at(uuid, text, boolean), core_key_find(text, uuid),
  core_key_find(text, uuid, boolean), core_key_learn(text, uuid), core_node_key_of(uuid), core_key_check() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_key_alias(uuid, text, uuid), core_key_find(text, uuid), core_key_find(text, uuid, boolean),
  core_key_learn(text, uuid) TO core_app;

RESET ROLE;
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
ALTER FUNCTION core_key_rec(uuid, text, text, uuid) OWNER TO core_rec;
SET LOCAL ROLE core_rec;
GRANT EXECUTE ON FUNCTION core_key_rec(uuid, text, text, uuid) TO core_owner;   -- after the owner change, as 07-record.sql
CREATE OR REPLACE FUNCTION node_rec() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE kk jsonb := nullif(current_setting('core.key', true), '')::jsonb;
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF kk IS NOT NULL AND NEW.id IS DISTINCT FROM (CASE WHEN kk ? 'space' THEN public.core_space_key_id((kk->>'space')::uuid, kk->>'key')
                                                       ELSE public.core_key_id_of(public.core_caller(), kk->>'key') END) THEN
      kk := NULL;
    END IF;
    INSERT INTO public.fact (node, body, source) VALUES (NEW.id, jsonb_build_object('op', 'node.create', 'rev', NEW.rev)
      || CASE WHEN kk IS NULL THEN '{}'::jsonb ELSE jsonb_strip_nulls(jsonb_build_object('key', kk->>'key', 'space', kk->>'space')) END, 'core');
  ELSE
    INSERT INTO public.fact (node, body, source) VALUES (NEW.id, jsonb_build_object('op', 'node.edit', 'rev', NEW.rev, 'prev', OLD.body), 'core');
  END IF;
  RETURN NULL;
END$$;
SET LOCAL ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
