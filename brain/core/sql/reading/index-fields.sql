-- sort_key: a record's place in the order of its last write and of the fields its kind's Type lists in list_orders, under each key it can be
-- read by. A find that bounds such a field reads only that range of the caller's keys, and a list in such an order reads only the first
-- records under the caller's keys, never the records of the kind that others hold.
--   a key       what the search table calls a key (core_search_keys): a holder of a see or change link to the record, or a collection it is in.
--               A right given or taken, a filing made or undone, adds or removes that key's rows in the same transaction
--   an entry    one per key, record and field, the records without the field too. v: the value as text; is_text: it was a string; x: a
--               number; e: the time it says, in seconds. Together they are the order core_find_sorted gives: present, a time, the time,
--               the text, seq. The field '' is the last write, for every record that has a kind: e is node.at in seconds
--   the Type    the node at the operator's key type:<kind>. It counts only while an operator wrote its current revision
--   sort_kind   one entry a kind. Absent: its Type lists no field
-- The write path keeps the entries of a kind that has a sort_kind entry. When the Type's list changes, the same transaction makes the
-- kind's field entries again (core_order_remake), so they are always there. A write takes a shared lock on its kind, a list change an
-- exclusive one.
SET ROLE core_owner;

CREATE TABLE sort_key (
  key   uuid NOT NULL,
  node  uuid NOT NULL,                     -- no key into node (as node_end): node_order_idx drops a record's entries when it goes
  field text NOT NULL,
  kind  text NOT NULL,
  seq   bigint NOT NULL,
  e     numeric,
  v     text COLLATE "C",
  is_text boolean NOT NULL,
  x     numeric,
  PRIMARY KEY (key, node, field)
);
-- left(v, 200): an index entry has a size limit, a value has none; whoever reads by it compares the whole value too
CREATE INDEX sort_key_o ON sort_key (key, kind, field, (v IS NOT NULL), (e IS NOT NULL), coalesce(e, 0), coalesce(left(v, 200), ''), seq)
  INCLUDE (node);
CREATE INDEX sort_key_t ON sort_key (key, kind, field, left(v, 200)) INCLUDE (seq, node) WHERE is_text;
CREATE INDEX sort_key_x ON sort_key (key, kind, field, x) INCLUDE (seq, node) WHERE x IS NOT NULL;
-- a key's records of one kind newest first: the page of a find by kind alone (core_find_cands). seq never changes; node.at is when the
-- writing transaction began, so the last write's order is not this one
CREATE INDEX sort_key_kind ON sort_key (key, kind, seq) INCLUDE (node) WHERE field = '';
CREATE INDEX sort_key_node ON sort_key (node);
ALTER TABLE sort_key ENABLE ROW LEVEL SECURITY;
 ALTER TABLE sort_key FORCE ROW LEVEL SECURITY;   -- no policy and no grant: only the owner's functions read it
CREATE TABLE sort_kind (
  kind   text PRIMARY KEY,
  fields text[] NOT NULL            -- what its Type lists, kept here so that a write of the kind need not read the Type
);
ALTER TABLE sort_kind ENABLE ROW LEVEL SECURITY;
 ALTER TABLE sort_kind FORCE ROW LEVEL SECURITY;

-- ---- The fields of a kind
-- The name of the Type that r (a parsed body) is, when node n is at the operator's key type:<name>, whoever wrote it; else NULL.
CREATE FUNCTION core_order_named(n uuid, r jsonb) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT r ->> 'name' WHERE r ->> 'kind' = 'Type' AND jsonb_typeof(r -> 'name') = 'string' AND length(r ->> 'name') BETWEEN 1 AND 94
     AND public.core_operator() IS NOT NULL AND n = public.core_key_id_of(public.core_operator(), 'type:' || (r ->> 'name'))
$$;

-- The same, but only when the first operator itself wrote the node's current revision; else NULL.
CREATE FUNCTION core_order_type(n uuid, r jsonb) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_order_named(n, r) WHERE EXISTS (SELECT 1 FROM public.node x WHERE x.id = n AND x.by = public.core_operator())
$$;

-- the field names a parsed Type body lists in list_orders, sorted, once each ('{}' when none)
CREATE FUNCTION core_order_list(r jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(SELECT DISTINCT f.v ->> 0 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(r -> 'list_orders') = 'array' THEN r -> 'list_orders'
                                                                       ELSE '[]'::jsonb END) f(v)
                WHERE jsonb_typeof(f.v) = 'string' AND (f.v ->> 0) ~ '^[A-Za-z_][A-Za-z0-9_]{0,63}$' ORDER BY 1)
$$;

-- the fields the Type at the operator's key type:<k> lists in list_orders, while the operator wrote its current revision ('{}'
-- when none, or when another wrote it: core_order_type)
CREATE FUNCTION core_order_fields(k text) RETURNS text[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT public.core_order_list(t.r) FROM (SELECT n.id, public.b2_json(n.body) AS r FROM public.node n
                     WHERE k IS NOT NULL AND length(k) BETWEEN 1 AND 94 AND public.core_operator() IS NOT NULL
                       AND n.id = public.core_key_id_of(public.core_operator(), 'type:' || k)) t
                    WHERE public.core_order_type(t.id, t.r) = k), '{}'::text[])
$$;

-- the kind a body is found under, as core_index_terms names it ('#kind:<kind>'), or NULL
CREATE FUNCTION core_order_kind(r jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE WHEN jsonb_typeof(r -> 'kind') = 'string' AND length(r ->> 'kind') BETWEEN 1 AND 94 THEN r ->> 'kind' END
$$;

-- ---- Writing the entries
-- the entries of one record: r its parsed body (b2_json), b its text, fs the fields
CREATE FUNCTION core_order_rows(n uuid, q bigint, b text, r jsonb, k text, fs text[])
RETURNS TABLE (node uuid, field text, kind text, seq bigint, e numeric, v text, is_text boolean, x numeric) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_variable
BEGIN
  RETURN QUERY SELECT n, f, k, q,
         CASE jsonb_typeof(r -> f)
           WHEN 'string' THEN public.core_time_epoch(r ->> f)
           WHEN 'number' THEN public.core_epoch(b::json #> ARRAY[f]) END,
         r ->> f, coalesce(jsonb_typeof(r -> f) = 'string', false),
         CASE WHEN jsonb_typeof(r -> f) = 'number' THEN (r -> f)::numeric END
    FROM unnest(fs) f;
END$$;

-- the entries of record n under the keys ks, from the record already read: its body parsed (r) and its kind (kd)
CREATE FUNCTION core_sort_rows_of(n uuid, sq bigint, t timestamptz, body text, r jsonb, kd text, ks uuid[])
RETURNS TABLE (key uuid, node uuid, field text, kind text, seq bigint, e numeric, v text, is_text boolean, x numeric) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE fs text[];
BEGIN
  IF kd IS NULL OR cardinality(ks) = 0 THEN RETURN; END IF;
  RETURN QUERY SELECT k.id, n, ''::text, kd, sq, extract(epoch FROM t), NULL::text, false, NULL::numeric FROM unnest(ks) k(id);
  SELECT f.fields INTO fs FROM public.sort_kind f WHERE f.kind = kd;
  IF fs IS NOT NULL THEN
    RETURN QUERY SELECT k.id, o.* FROM public.core_order_rows(n, sq, body, r, kd, fs) o, unnest(ks) k(id);
  END IF;
END$$;

-- the entries of record n under the keys ks: its last write, and the fields of its kind's sort_kind entry when it has one
CREATE FUNCTION core_sort_rows(n uuid, ks uuid[])
RETURNS TABLE (key uuid, node uuid, field text, kind text, seq bigint, e numeric, v text, is_text boolean, x numeric) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT o.* FROM (SELECT d.id, d.seq, d.at, d.body, public.b2_json(d.body) AS r FROM public.node d WHERE d.id = n OFFSET 0) b,
         LATERAL public.core_sort_rows_of(b.id, b.seq, b.at, b.body, b.r, public.core_order_kind(b.r), ks) o
$$;

-- Kind k's list is now fs ('{}': none): its field entries are made again in the transaction that changed the list, so a find by a field
-- always reads entries that are there. It holds the kind's lock alone: a write of a record of the kind waits for it, and it for them.
CREATE FUNCTION core_order_remake(k text, fs text[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261211, hashtext(k));
  IF cardinality(fs) = 0 THEN DELETE FROM public.sort_kind WHERE kind = k;
  ELSE INSERT INTO public.sort_kind (kind, fields) VALUES (k, fs) ON CONFLICT (kind) DO UPDATE SET fields = EXCLUDED.fields; END IF;
  DELETE FROM public.sort_key o USING public.node_now h WHERE h.kind = k AND o.node = h.node AND o.field <> '';
  INSERT INTO public.sort_key (key, node, field, kind, seq, e, v, is_text, x)
    SELECT y.id, o.* FROM (SELECT n.id, n.seq, n.body, public.b2_json(n.body) AS r FROM public.node_now h JOIN public.node n ON n.id = h.node
                            WHERE h.kind = k OFFSET 0) t,
         LATERAL public.core_order_rows(t.id, t.seq, t.body, t.r, k, fs) o, unnest(public.core_search_keys(t.id)) y(id)
     WHERE public.core_order_kind(t.r) = k
    ON CONFLICT DO NOTHING;
END$$;

-- A record's entries follow its writes; a deleted record's go. A write of the node at a type:<name> key that changes the list which
-- counts makes that kind's entries again (core_order_remake): written by somebody other than the operator, or deleted, no list counts.
-- An edit that keeps the kind changes its entries in place: its keys did not move.
CREATE FUNCTION order_idx_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r jsonb; k text; o jsonb; k0 text; tn text; tn0 text; fs text[]; ts text[] := '{}'; ts0 text[] := '{}';
BEGIN
  -- a deleted record's entries go with it (sort_key has no key into node: such a key alters node's own catalog entry, which the nodata
  -- check refuses); a list change of its kind in flight finishes first, so the delete sees its entries
  IF TG_OP = 'DELETE' THEN
    o := public.b2_json(OLD.body); k0 := public.core_order_kind(o); tn0 := public.core_order_named(OLD.id, o);
    IF tn0 IS NOT NULL AND EXISTS (SELECT 1 FROM public.sort_kind f WHERE f.kind = tn0) THEN PERFORM public.core_order_remake(tn0, '{}'); END IF;
    PERFORM pg_advisory_xact_lock_shared(20261211, hashtext(k0)) WHERE k0 IS NOT NULL;
    DELETE FROM public.sort_key WHERE node = OLD.id;
    RETURN NULL;
  END IF;
  r := public.b2_json(NEW.body); k := public.core_order_kind(r);
  tn := public.core_order_named(NEW.id, r);
  IF tn IS NOT NULL AND NEW."by" = public.core_operator() THEN ts := public.core_order_list(r); END IF;
  IF TG_OP = 'UPDATE' THEN
    o := public.b2_json(OLD.body); k0 := public.core_order_kind(o); tn0 := public.core_order_named(OLD.id, o);
    IF tn0 IS NOT NULL AND OLD."by" = public.core_operator() THEN ts0 := public.core_order_list(o); END IF;
  END IF;
  IF tn0 IS NOT NULL AND tn0 IS DISTINCT FROM tn AND EXISTS (SELECT 1 FROM public.sort_kind f WHERE f.kind = tn0) THEN
    PERFORM public.core_order_remake(tn0, '{}'); ts0 := '{}';
  END IF;
  IF tn IS NOT NULL AND ts IS DISTINCT FROM ts0 THEN PERFORM public.core_order_remake(tn, ts); END IF;
  -- a new record has no key yet (a link or a filing needs the record first): its entries come with its first key
  IF TG_OP = 'INSERT' THEN RETURN NULL; END IF;
  -- a list change of either kind in flight finishes first, and one that comes later reads this body once it commits
  PERFORM pg_advisory_xact_lock_shared(20261211, h) FROM (SELECT DISTINCT hashtext(x) AS h FROM unnest(ARRAY[k, k0]) x WHERE x IS NOT NULL ORDER BY 1) y;
  IF k IS NOT DISTINCT FROM k0 AND k IS NOT NULL THEN
    UPDATE public.sort_key o SET seq = w.seq, e = w.e, v = w.v, is_text = w.is_text, x = w.x
      FROM (SELECT DISTINCT ON (y.field) y.* FROM public.core_sort_rows_of(NEW.id, NEW.seq, NEW.at, NEW.body, r, k, ARRAY[NULL::uuid]) y) w
     WHERE o.node = NEW.id AND o.field = w.field AND (o.seq, o.e, o.v, o.is_text, o.x) IS DISTINCT FROM (w.seq, w.e, w.v, w.is_text, w.x);
    RETURN NULL;
  END IF;
  DELETE FROM public.sort_key WHERE node = NEW.id;
  INSERT INTO public.sort_key SELECT * FROM public.core_sort_rows_of(NEW.id, NEW.seq, NEW.at, NEW.body, r, k, public.core_search_keys(NEW.id))
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER node_order_idx AFTER INSERT OR UPDATE OF body, at OR DELETE ON node FOR EACH ROW EXECUTE FUNCTION order_idx_node();

-- A see or change link is made or goes: its holder's entries of the record are there exactly while the holder is
-- one of its keys (core_search_keys). The record is held (FOR SHARE) so that a write of it, or a list change of its kind, comes wholly
-- before or after.
CREATE FUNCTION order_idx_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE s uuid := CASE WHEN TG_OP = 'DELETE' THEN OLD.src ELSE NEW.src END; d uuid := CASE WHEN TG_OP = 'DELETE' THEN OLD.dst ELSE NEW.dst END;
        n public.node; r jsonb; kd text;
BEGIN
  SELECT * INTO n FROM public.node WHERE id = d FOR SHARE;
  r := public.b2_json(n.body); kd := public.core_order_kind(r);
  IF kd IS NULL THEN RETURN NULL; END IF;                    -- a record of no kind has no entries
  PERFORM pg_advisory_xact_lock_shared(20261211, hashtext(kd));
  IF public.core_is_key(s, d) THEN
    INSERT INTO public.sort_key SELECT * FROM public.core_sort_rows_of(d, n.seq, n.at, n.body, r, kd, ARRAY[s]) ON CONFLICT DO NOTHING;
  ELSE
    DELETE FROM public.sort_key WHERE key = s AND node = d;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_order_idx_i AFTER INSERT ON link FOR EACH ROW WHEN (NEW.kind IN (2, 3)) EXECUTE FUNCTION order_idx_link();
CREATE TRIGGER link_order_idx_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (2, 3)) EXECUTE FUNCTION order_idx_link();

-- A record is filed or unfiled: each collection above it is a key of it, as a link's holder is. The records are held and their kinds
-- locked as order_idx_link does.
CREATE FUNCTION order_idx_in_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_order_hold(ARRAY(SELECT DISTINCT a.node FROM added a WHERE a.kind = 5));
  INSERT INTO public.sort_key SELECT r.* FROM (SELECT DISTINCT a.anc, a.node FROM added a WHERE a.kind = 5) p,
         LATERAL public.core_sort_rows(p.node, ARRAY[p.anc]) r ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER closure_order_idx_i AFTER INSERT ON closure REFERENCING NEW TABLE AS added FOR EACH STATEMENT EXECUTE FUNCTION order_idx_in_add();

CREATE FUNCTION order_idx_in_drop() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_order_hold(ARRAY(SELECT DISTINCT d.node FROM dropped d WHERE d.kind = 5));
  DELETE FROM public.sort_key s USING (SELECT DISTINCT d.anc, d.node FROM dropped d WHERE d.kind = 5) p
   WHERE s.key = p.anc AND s.node = p.node AND NOT public.core_is_key(p.anc, p.node);
  RETURN NULL;
END$$;
CREATE TRIGGER closure_order_idx_d AFTER DELETE ON closure REFERENCING OLD TABLE AS dropped FOR EACH STATEMENT EXECUTE FUNCTION order_idx_in_drop();

-- Holds these records (FOR SHARE, in order) and takes the shared lock of each of their kinds, as a write of a record does.
CREATE FUNCTION core_order_hold(ns uuid[]) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock_shared(20261211, h)
     FROM (SELECT DISTINCT hashtext(k.kd) AS h FROM (SELECT public.core_order_kind(public.b2_json(n.body)) AS kd FROM public.node n
                                                     WHERE n.id = ANY (ns) ORDER BY n.id FOR SHARE) k WHERE k.kd IS NOT NULL ORDER BY 1) x;
END$$;

-- ---- Made again from the truth, and checked against it (operating/made.sql)
-- The kinds whose Type lists fields, and those fields: from the Types at the operator's keys type:<kind>.
CREATE FUNCTION core_sort_kind_rebuilt() RETURNS TABLE (kind text, fields text[]) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT k.kind, public.core_order_fields(k.kind)
    FROM (SELECT DISTINCT public.core_order_named(n.id, public.b2_json(n.body)) AS kind
            FROM public.node_now h JOIN public.node n ON n.id = h.node WHERE h.kind = 'Type') k
   WHERE k.kind IS NOT NULL AND cardinality(public.core_order_fields(k.kind)) > 0
$$;
CREATE FUNCTION core_sort_kind_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_sort_kind_rebuilt() r FULL JOIN public.sort_kind f ON f.kind = r.kind
   WHERE r.fields IS DISTINCT FROM f.fields $$;
-- Emptied and made again, as the register says (operating/made.sql); core_sort_key_rebuild, next in the register, makes the entries.
-- Answers the rows it made.
CREATE FUNCTION core_sort_kind_rebuild() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  DELETE FROM public.sort_kind;
  INSERT INTO public.sort_kind (kind, fields) SELECT r.kind, r.fields FROM public.core_sort_kind_rebuilt() r;
  GET DIAGNOSTICS c = ROW_COUNT;
  RETURN c;
END$$;

-- What the entries should be: under every key of every record that has a kind (those with ids from lo to hi; no bound: all), its last
-- write, and the fields sort_kind lists for its kind (core_sort_kind_check holds sort_kind to the Types). The bounds are a range of the primary key, so a plan made once for any bounds reads only that
-- range.
CREATE FUNCTION core_sort_key_rebuilt(lo uuid DEFAULT NULL, hi uuid DEFAULT NULL) RETURNS TABLE (key uuid, node uuid, field text, kind text, seq bigint, e numeric, v text, is_text boolean, x numeric)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT y.id, o.* FROM (SELECT n.id, n.seq, n.at, n.body, public.b2_json(n.body) AS r FROM public.node n
                         WHERE n.id BETWEEN coalesce(lo, '00000000-0000-0000-0000-000000000000') AND coalesce(hi, 'ffffffff-ffff-ffff-ffff-ffffffffffff') OFFSET 0) t,
         LATERAL (SELECT public.core_order_kind(t.r) AS kd) c,
         LATERAL (SELECT t.id, ''::text, c.kd, t.seq, extract(epoch FROM t.at), NULL::text, false, NULL::numeric
                  UNION ALL
                  SELECT * FROM public.core_order_rows(t.id, t.seq, t.body, t.r, c.kd,
                                                       coalesce((SELECT f.fields FROM public.sort_kind f WHERE f.kind = c.kd), '{}'))) o,
         unnest(public.core_search_keys(t.id)) y(id)
   WHERE c.kd IS NOT NULL
$$;
-- How many entries differ.
CREATE FUNCTION core_sort_key_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_sort_key_rebuilt() r FULL JOIN public.sort_key o
      ON o.key = r.key AND o.node = r.node AND o.field = r.field
   WHERE (o.key, o.node, o.kind, o.seq, o.e, o.v, o.is_text, o.x) IS DISTINCT FROM (r.key, r.node, r.kind, r.seq, r.e, r.v, r.is_text, r.x)
$$;
-- Emptied and made again, as the register says: only from core_made_rebuild, with the door shut, so it takes no lock. The records are
-- read 500 at a time by id only to bound memory.
-- It does not ask the check first: that would make every entry twice. Answers the entries it made.
CREATE FUNCTION core_sort_key_rebuild() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint := 0; i bigint; ns uuid[]; past uuid;
BEGIN
  DELETE FROM public.sort_key;
  LOOP
    ns := ARRAY(SELECT x.id FROM public.node x WHERE past IS NULL OR x.id > past ORDER BY x.id LIMIT 500);
    EXIT WHEN cardinality(ns) = 0;
    INSERT INTO public.sort_key (key, node, field, kind, seq, e, v, is_text, x) SELECT r.* FROM public.core_sort_key_rebuilt(ns[1], ns[cardinality(ns)]) r;
    GET DIAGNOSTICS i = ROW_COUNT; c := c + i;
    past := ns[cardinality(ns)];
  END LOOP;
  RETURN c;
END$$;
