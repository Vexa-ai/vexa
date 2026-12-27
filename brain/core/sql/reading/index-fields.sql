-- sort_key: a record's place in the order of its last write and of the fields its kind's Type lists in list_orders, under each key it can be
-- read by. A find that bounds such a field reads only that range of the caller's keys, and a list in such an order reads only the first
-- records under the caller's keys, never the records of the kind that others hold.
--   a key       what search_idx calls a key (core_search_keys): a holder of a see or change link to the record, or a collection it is in.
--               A right given or taken, a filing made or undone, adds or removes that key's rows in the same transaction
--   an entry    one per key, record and field, the records without the field too. v: the value as text; is_text: it was a string; x: a
--               number; e: the time it says, in seconds. Together they are the order core_find_sorted gives: present, a time, the time,
--               the text, seq. The field '' is the last write, for every record that has a kind: e is node.at in seconds
--   state       0, live. The lists read only live entries; the index holds the state, so reading them is a range, not a filter
--   the Type    the node at the operator's key type:<kind>. It counts only while an operator wrote its current revision
--   sort_kind  one entry a kind. Absent: its Type lists no field. done: every record of the kind has its entries; until then the kind is
--               read the old way, with the same answers
-- The write path keeps the entries of a kind that has a sort_kind entry. When the Type's list changes, the kind's entries go and its
-- sort_kind entry starts anew; core_search_drain, which runs all the time, fills it. A write takes a shared lock on its kind, a fill or a
-- drop an exclusive one.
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
  state smallint NOT NULL DEFAULT 0,       -- 0 live, the only state written; a list reads only 0, so a record can leave the lists untouched
  PRIMARY KEY (key, node, field)
);
-- left(v, 200): an index entry has a size limit, a value has none; whoever reads by it compares the whole value too
CREATE INDEX sort_key_o ON sort_key (key, kind, field, state, (v IS NOT NULL), (e IS NOT NULL), coalesce(e, 0), coalesce(left(v, 200), ''), seq);
CREATE INDEX sort_key_t ON sort_key (key, kind, field, state, left(v, 200)) INCLUDE (seq, node) WHERE is_text;
CREATE INDEX sort_key_x ON sort_key (key, kind, field, state, x) INCLUDE (seq, node) WHERE x IS NOT NULL;
-- a key's records newest first by seq alone, of any kind: the order of a find with words. seq never changes, node.at is when the writing
-- transaction began, so the last write's order is not this one
CREATE INDEX sort_key_s ON sort_key (key, state, seq) INCLUDE (node) WHERE field = '';
CREATE INDEX sort_key_node ON sort_key (node);
ALTER TABLE sort_key ENABLE ROW LEVEL SECURITY;
 ALTER TABLE sort_key FORCE ROW LEVEL SECURITY;   -- no policy and no grant: only the owner's functions read it, like search_idx
-- Read by nothing since step 139 (sort_key took its place); a record that goes takes its entries with it. It goes with the next step
-- that clears old tables.
CREATE TABLE sort_entry (
  node  uuid NOT NULL,
  field text NOT NULL,
  kind  text NOT NULL,
  seq   bigint NOT NULL,
  e     numeric,
  v     text COLLATE "C",
  is_text boolean NOT NULL,
  x     numeric,
  PRIMARY KEY (node, field)
);
CREATE INDEX sort_entry_o ON sort_entry (kind, field, (v IS NOT NULL), (e IS NOT NULL), coalesce(e, 0), coalesce(left(v, 200), ''), seq);
CREATE INDEX sort_entry_t ON sort_entry (kind, field, left(v, 200)) INCLUDE (seq, node) WHERE is_text;
CREATE INDEX sort_entry_x ON sort_entry (kind, field, x) INCLUDE (seq, node) WHERE x IS NOT NULL;
ALTER TABLE sort_entry ENABLE ROW LEVEL SECURITY;
 ALTER TABLE sort_entry FORCE ROW LEVEL SECURITY;
CREATE FUNCTION sort_entry_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.sort_entry WHERE node = OLD.id;
  RETURN NULL;
END$$;
CREATE TRIGGER node_sort_entry_gone AFTER DELETE ON node FOR EACH ROW EXECUTE FUNCTION sort_entry_gone();
-- The fill of the last-write entries of records written before this table: upto, the last record it covered (by id); done, all are there.
-- A new database has nothing to fill.
CREATE TABLE sort_key_fill (upto uuid, done boolean NOT NULL);
INSERT INTO sort_key_fill (upto, done) VALUES (NULL, true);
ALTER TABLE sort_key_fill ENABLE ROW LEVEL SECURITY;
 ALTER TABLE sort_key_fill FORCE ROW LEVEL SECURITY;
CREATE TABLE sort_kind (
  kind   text PRIMARY KEY,
  upto   uuid,
  done   boolean NOT NULL DEFAULT false,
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

-- the kind a body is indexed under, as core_find_terms names it ('#kind:<kind>'), or NULL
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
           WHEN 'string' THEN CASE WHEN (r ->> f) ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$'
                                    AND substr(r ->> f, 18, 2) <> '60' AND pg_input_is_valid(r ->> f, 'timestamptz')
                               THEN extract(epoch FROM (r ->> f)::timestamptz) END      -- core_when_rec's own reading: keep the two the same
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

-- The field entries of these kinds and their sort_kind entries go: the kinds are read the old way until a fill covers them again. The
-- last-write entries stay. They are found through the kinds' heads; while some record has no head yet (the head fill runs, or its undo),
-- the entries are found by their kind, every one of them, so none of a record without a head is left behind. Rows changed.
CREATE FUNCTION core_order_drop(ks text[]) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d bigint; f bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(20261211, h) FROM (SELECT DISTINCT hashtext(k) AS h FROM unnest(ks) k ORDER BY 1) x;
  IF public.core_heads_filled() THEN
    DELETE FROM public.sort_key s USING public.node_head h
     WHERE h.kind = ANY (ks) AND s.node = h.node AND s.kind = ANY (ks) AND s.field <> '';
  ELSE
    DELETE FROM public.sort_key s WHERE s.kind = ANY (ks) AND s.field <> '';
  END IF;
  GET DIAGNOSTICS d = ROW_COUNT;
  DELETE FROM public.sort_kind WHERE kind = ANY (ks); GET DIAGNOSTICS f = ROW_COUNT;
  RETURN d + f;
END$$;

-- A record's entries are made again under each of its keys when it is written; a deleted record's go. A write of a node
-- at a type:<name> key that changes the list which counts drops that kind's index, and a fill starts anew when there is a list: written by
-- somebody other than the operator, or deleted, no list counts.
CREATE FUNCTION order_idx_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r jsonb; k text; o jsonb; k0 text; tn text; tn0 text; fs text[]; ts text[] := '{}'; ts0 text[] := '{}';
BEGIN
  -- a deleted record's entries go with it (the key into node did this; such a key alters node's own catalog entry, which
  -- the nodata check refuses); a fill batch of its kind in flight finishes first, so the delete sees that batch's entries
  IF TG_OP = 'DELETE' THEN
    o := public.b2_json(OLD.body); k0 := public.core_order_kind(o); tn0 := public.core_order_named(OLD.id, o);
    IF tn0 IS NOT NULL THEN PERFORM public.core_order_drop(ARRAY[tn0]); END IF;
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
  IF tn0 IS NOT NULL AND tn0 IS DISTINCT FROM tn THEN PERFORM public.core_order_drop(ARRAY[tn0]); ts0 := '{}'; END IF;
  IF tn IS NOT NULL AND ts IS DISTINCT FROM ts0 THEN
    PERFORM public.core_order_drop(ARRAY[tn]);
    IF cardinality(ts) > 0 THEN INSERT INTO public.sort_kind (kind, fields) VALUES (tn, ts); END IF;
  END IF;
  -- a new record has no key yet (a link or a filing needs the record first): its entries come with its first key
  IF TG_OP = 'INSERT' THEN RETURN NULL; END IF;
  -- a fill batch of either kind in flight finishes first, and the next one reads this body once it commits
  PERFORM pg_advisory_xact_lock_shared(20261211, h) FROM (SELECT DISTINCT hashtext(x) AS h FROM unnest(ARRAY[k, k0]) x WHERE x IS NOT NULL ORDER BY 1) y;
  DELETE FROM public.sort_key WHERE node = NEW.id;
  INSERT INTO public.sort_key SELECT * FROM public.core_sort_rows_of(NEW.id, NEW.seq, NEW.at, NEW.body, r, k, public.core_search_keys(NEW.id))
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER node_order_idx AFTER INSERT OR UPDATE OF body, at OR DELETE ON node FOR EACH ROW EXECUTE FUNCTION order_idx_node();

-- A see or change link is made or goes: its holder's entries of the record come or go, unless another link or a filing still keys them. The
-- record is held (FOR SHARE) so that a write of it, or a fill batch that holds it, comes wholly before or after.
CREATE FUNCTION order_idx_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE s uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.src ELSE OLD.src END; d uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.dst ELSE OLD.dst END;
        n public.node; r jsonb; kd text;
BEGIN
  SELECT * INTO n FROM public.node WHERE id = d FOR SHARE;
  r := public.b2_json(n.body); kd := public.core_order_kind(r);
  -- a record of no kind has no entries
  IF kd IS NULL THEN RETURN NULL; END IF;
  PERFORM pg_advisory_xact_lock_shared(20261211, hashtext(kd));
  IF TG_OP = 'INSERT' THEN
    INSERT INTO public.sort_key SELECT * FROM public.core_sort_rows_of(d, n.seq, n.at, n.body, r, kd, ARRAY[s]) ON CONFLICT DO NOTHING;
  ELSIF NOT s = ANY (public.core_search_keys(d)) THEN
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
   WHERE s.key = p.anc AND s.node = p.node AND NOT p.anc = ANY (public.core_search_keys(p.node));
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

-- The fill of kind k: the entries of its next lim records by id, found by their heads. While the kind has its sort_kind entry, writes keep
-- the kind's entries; `done` once a batch reads fewer than lim records. Returns the entries it wrote, 0 when a write of the kind has its lock
-- (call again later) or the Type lists no field, NULL once done. A batch commits with its place, and doing one again writes nothing twice.
CREATE FUNCTION core_order_fill(k text, lim int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE fs text[]; pos uuid; fin boolean; ns uuid[]; i bigint;
BEGIN
  IF NOT public.core_fill_may(held => false) OR NOT public.core_lists_fill_on() THEN RETURN 0; END IF;   -- core_fill_may says no, or the lists' fill is stopped
  IF k IS NULL OR length(k) NOT BETWEEN 1 AND 94 OR coalesce(lim, 0) < 1 THEN RETURN 0; END IF;
  IF NOT public.core_heads_filled() THEN RETURN 0; END IF;           -- the kind's records are found by their heads: those come first
  IF NOT pg_try_advisory_xact_lock(20261211, hashtext(k)) THEN RETURN 0; END IF;
  fs := public.core_order_fields(k);
  IF cardinality(fs) = 0 THEN RETURN 0; END IF;
  SELECT f.upto, f.done INTO pos, fin FROM public.sort_kind f WHERE f.kind = k;
  IF fin THEN RETURN NULL; END IF;
  ns := ARRAY(SELECT h.node FROM public.node_head h WHERE h.kind = k AND (pos IS NULL OR h.node > pos) ORDER BY h.node LIMIT lim);
  INSERT INTO public.sort_key (key, node, field, kind, seq, e, v, is_text, x)
    SELECT y.id, o.* FROM (SELECT n.id, n.seq, n.body, public.b2_json(n.body) AS r FROM public.node n WHERE n.id = ANY (ns) OFFSET 0) t,
         LATERAL public.core_order_rows(t.id, t.seq, t.body, t.r, k, fs) o, unnest(public.core_search_keys(t.id)) y(id)
     WHERE public.core_order_kind(t.r) = k
    ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS i = ROW_COUNT;
  INSERT INTO public.sort_kind (kind, upto, done, fields) VALUES (k, coalesce(ns[cardinality(ns)], pos), coalesce(cardinality(ns), 0) < lim, fs)
    ON CONFLICT (kind) DO UPDATE SET upto = EXCLUDED.upto, done = EXCLUDED.done;
  IF coalesce(cardinality(ns), 0) < lim THEN RETURN NULL; END IF;
  RETURN i;
END$$;

-- In a database moved from before sort_key the step leaves sort_key_fill empty. Until the fill's first call no list takes sort_key for
-- complete; that call makes the row and starts every kind anew, since the kinds' marks were made for sort_entry.
CREATE FUNCTION core_sort_key_begun() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.sort_key_fill) $$;
CREATE FUNCTION core_sort_kind_done(k text) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_sort_key_begun() AND EXISTS (SELECT 1 FROM public.sort_kind d WHERE d.kind = k AND d.done) $$;
CREATE FUNCTION core_sort_key_begin() RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_sort_key_begun() THEN RETURN; END IF;
  LOCK TABLE public.sort_key_fill IN EXCLUSIVE MODE;                -- two first calls make one row
  IF public.core_sort_key_begun() THEN RETURN; END IF;
  INSERT INTO public.sort_key_fill (upto, done) VALUES (NULL, false);
  UPDATE public.sort_kind SET upto = NULL, done = false;
END$$;

-- The fill of the last-write entries: the next lim records by id, under every key each has. The records of a batch are held against
-- writes (FOR NO KEY UPDATE, which a write and order_idx_link's FOR SHARE wait for), so each one's entries are those of one committed
-- state. Returns the entries it wrote; 0 when a record of the batch is held by a write (call again later); NULL once done.
CREATE FUNCTION core_sort_key_fill(lim int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE pos uuid; ns uuid[]; i bigint;
BEGIN
  IF NOT public.core_fill_may(held => false) OR NOT public.core_lists_fill_on() THEN RETURN 0; END IF;   -- core_fill_may says no, or the lists' fill is stopped
  SELECT f.upto INTO pos FROM public.sort_key_fill f WHERE NOT f.done FOR UPDATE SKIP LOCKED;   -- one batch at a time
  IF NOT FOUND OR coalesce(lim, 0) < 1 THEN RETURN NULL; END IF;
  BEGIN
    ns := ARRAY(SELECT n.id FROM public.node n WHERE pos IS NULL OR n.id > pos ORDER BY n.id LIMIT lim FOR NO KEY UPDATE NOWAIT);
  EXCEPTION WHEN lock_not_available THEN RETURN 0;
  END;
  INSERT INTO public.sort_key SELECT r.* FROM unnest(ns) n(id), LATERAL public.core_sort_rows(n.id, public.core_search_keys(n.id)) r
   WHERE r.field = '' ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS i = ROW_COUNT;
  UPDATE public.sort_key_fill SET upto = coalesce(ns[cardinality(ns)], pos), done = coalesce(cardinality(ns), 0) < lim;
  IF coalesce(cardinality(ns), 0) < lim THEN RETURN NULL; END IF;
  RETURN i;
END$$;

-- Goes on with the last-write entries and the kinds that are not filled, a batch at a time, for about ms milliseconds. Returns the
-- entries it wrote.
-- The lists' fill is not held by fills_on: until it ends, a list by a listed field of more records than a sort may take (find_sort_nodes)
-- is refused. lists_fill_on, true by default, is its own stop; whoever runs the database sets it.
CREATE FUNCTION core_order_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); k text; r bigint; c bigint := 0;
BEGIN
  IF NOT public.core_fill_may(held => false) OR NOT public.core_lists_fill_on() THEN RETURN 0; END IF;   -- core_fill_may says no, or the lists' fill is stopped
  PERFORM public.core_sort_key_begin();
  LOOP
    IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
    r := public.core_sort_key_fill(500); c := c + coalesce(r, 0);
    EXIT WHEN r IS NULL OR r = 0;
  END LOOP;
  FOR k IN SELECT f.kind FROM public.sort_kind f WHERE NOT f.done ORDER BY f.kind LOOP
    LOOP
      IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
      r := public.core_order_fill(k, 500); c := c + coalesce(r, 0);
      EXIT WHEN r IS NULL OR r = 0;                       -- done, or a write of the kind is open: the next call goes on
    END LOOP;
  END LOOP;
  RETURN c;
END$$;

-- What the entries should be: under every key of every record that has a kind, its last write once that fill is done, and the fields its
-- Type lists once its kind is filled. What is still being filled is not judged.
CREATE FUNCTION core_order_idx_rebuilt() RETURNS TABLE (key uuid, node uuid, field text, kind text, seq bigint, e numeric, v text, is_text boolean, x numeric)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT y.id, o.* FROM (SELECT n.id, n.seq, n.at, n.body, public.b2_json(n.body) AS r FROM public.node n OFFSET 0) t,
         LATERAL (SELECT public.core_order_kind(t.r) AS kd) c,
         LATERAL (SELECT t.id, ''::text, c.kd, t.seq, extract(epoch FROM t.at), NULL::text, false, NULL::numeric
                   WHERE EXISTS (SELECT 1 FROM public.sort_key_fill f WHERE f.done)
                  UNION ALL
                  SELECT * FROM public.core_order_rows(t.id, t.seq, t.body, t.r, c.kd, public.core_order_fields(c.kd))
                   WHERE public.core_sort_kind_done(c.kd)) o,
         unnest(public.core_search_keys(t.id)) y(id)
   WHERE c.kd IS NOT NULL
$$;
CREATE FUNCTION core_order_idx_diff() RETURNS TABLE (key uuid, node uuid, field text, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.key, o.key), coalesce(r.node, o.node), coalesce(r.field, o.field),
         CASE WHEN o.node IS NULL THEN 'missing' WHEN r.node IS NULL THEN 'too many' ELSE 'differs' END
    FROM public.core_order_idx_rebuilt() r
    FULL JOIN (SELECT i.* FROM public.sort_key i
                WHERE CASE WHEN i.field = '' THEN EXISTS (SELECT 1 FROM public.sort_key_fill f WHERE f.done)
                           ELSE public.core_sort_key_begun() AND NOT EXISTS (SELECT 1 FROM public.sort_kind f WHERE f.kind = i.kind AND NOT f.done) END) o
      ON o.key = r.key AND o.node = r.node AND o.field = r.field
   WHERE (o.key, o.node, o.kind, o.seq, o.e, o.v, o.is_text, o.x) IS DISTINCT FROM (r.key, r.node, r.kind, r.seq, r.e, r.v, r.is_text, r.x)
$$;
CREATE FUNCTION core_order_idx_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_order_idx_diff() $$;
CREATE FUNCTION core_order_idx_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(20261211, h) FROM (SELECT DISTINCT hashtext(f.kind) AS h FROM public.sort_kind f ORDER BY 1) x;
  CREATE TEMP TABLE core_order_idx_rb ON COMMIT DROP AS SELECT d.key, d.node, d.field FROM public.core_order_idx_diff() d;
  DELETE FROM public.sort_key o USING pg_temp.core_order_idx_rb d WHERE o.key = d.key AND o.node = d.node AND o.field = d.field;
  INSERT INTO public.sort_key (key, node, field, kind, seq, e, v, is_text, x)
    SELECT r.* FROM public.core_order_idx_rebuilt() r WHERE (r.key, r.node, r.field) IN (SELECT d.key, d.node, d.field FROM pg_temp.core_order_idx_rb d);
  SELECT count(*) INTO c FROM pg_temp.core_order_idx_rb;
  DROP TABLE pg_temp.core_order_idx_rb;
  RETURN c;
END$$;

-- ---- Reading them: which candidates a condition leaves
-- true when one where item bounds its field (core_order_field says how)
CREATE FUNCTION core_order_bounds(i jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT jsonb_typeof(i) = 'object' AND coalesce(i ->> 'path', '') ~ '^record[.][A-Za-z_][A-Za-z0-9_]{0,63}$'
     AND (i ->> 'op' IN ('past', 'future')
          OR (i ->> 'op' IN ('past_within', 'future_within') AND jsonb_typeof(i -> 'value') = 'number')
          OR (i ->> 'op' IN ('lt', 'le', 'gt', 'ge') AND jsonb_typeof(i -> 'value') IN ('string', 'number')))
$$;

-- The field that one condition limits to a set of values, or NULL: `eq` with a string or a number, `in` with a list of them, or an "any" of
-- such conditions all on one field. A record matches only when its field is one of the values, so the field's entries with those values
-- hold every match; core_when_rec still judges each.
CREATE FUNCTION core_order_eq(i jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN count(*) > 0 AND count(*) = count(l.f) AND count(DISTINCT l.f) = 1 THEN min(l.f) END
    FROM jsonb_array_elements(CASE WHEN jsonb_typeof(i) IS DISTINCT FROM 'object' OR i ? 'all' THEN '[]'::jsonb
                                   WHEN i ? 'any' THEN CASE WHEN jsonb_typeof(i -> 'any') = 'array' THEN i -> 'any' ELSE '[]'::jsonb END
                                   ELSE jsonb_build_array(i) END) a(v)
    LEFT JOIN LATERAL (
      SELECT substr(a.v ->> 'path', 8) AS f
       WHERE jsonb_typeof(a.v) = 'object' AND NOT (a.v ? 'all' OR a.v ? 'any')
         AND coalesce(a.v ->> 'path', '') ~ '^record[.][A-Za-z_][A-Za-z0-9_]{0,63}$'
         AND ((a.v ->> 'op' = 'eq' AND jsonb_typeof(a.v -> 'value') IN ('string', 'number'))
              OR (a.v ->> 'op' = 'in' AND jsonb_typeof(a.v -> 'value') = 'array' AND jsonb_array_length(a.v -> 'value') > 0
                  AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(a.v -> 'value') y WHERE jsonb_typeof(y) NOT IN ('string', 'number'))))) l ON true
$$;

-- the where's items find reads candidates by: its top-level all's, or the where itself as one item when it is an any (core_when_rec: all
-- first); '[]' else
CREATE FUNCTION core_order_items(w jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN jsonb_typeof(w -> 'all') = 'array' THEN w -> 'all' WHEN jsonb_typeof(w) = 'object' AND NOT w ? 'all' AND w ? 'any' THEN jsonb_build_array(w)
              ELSE '[]'::jsonb END
$$;

-- The field to read candidates by: one that kind k's Type lists and a condition limits to a set of values, else the first one a condition
-- bounds. NULL when there is none, or while the kind's index is not filled. A condition bounds a field when its path is record.<field> and
-- its test is past, future, past_within or future_within (with a number), or lt, le, gt or ge with a string or a number. A group does not
-- bound, and record.facts is never such a field.
CREATE FUNCTION core_order_field(k text, w jsonb) RETURNS text LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT i.f FROM (SELECT coalesce(public.core_order_eq(a.v),
                                   CASE WHEN public.core_order_bounds(a.v) AND NOT (a.v ? 'all' OR a.v ? 'any') THEN substr(a.v ->> 'path', 8) END) AS f,
                          public.core_order_eq(a.v) IS NOT NULL AS eq, a.o
                     FROM jsonb_array_elements(public.core_order_items(w)) WITH ORDINALITY a(v, o)) i
   WHERE i.f <> 'facts' AND i.f = ANY (public.core_order_fields(k))
     AND public.core_sort_kind_done(k) ORDER BY i.eq DESC, i.o LIMIT 1
$$;

-- the candidates of kind k under the keys ks whose field f is inside every bound and in every set the where's items (core_order_items) put
-- on it: by seq (up: ascending), past `below` when given, at most n. Each key's range is read on its own and the ranges are merged, as
-- core_find merges its keys. A superset of the records the where matches under those keys; core_when_rec still judges each.
CREATE FUNCTION core_order_cands(ks uuid[], k text, f text, w jsonb, below bigint, up boolean, n int)
RETURNS TABLE (seq bigint, node uuid) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE i jsonb; o text; v jsonb; now_s numeric := extract(epoch FROM now()); t text; ls text; lp text; lx text; op text;
        tm text := ' AND o.v IS NOT NULL AND o.e IS NOT NULL AND coalesce(o.e, 0) ';   -- as sort_key_o has it
BEGIN
  -- each bound is a fixed fragment and each value a literal of its own type (format %s of a numeric, %L of a string): no text of the
  -- where becomes SQL; the plan sees the bounds and the sets, so the range is one index read and a set one read per value
  -- an entry whose node is gone (no key into node: a TRUNCATE or a replica-mode restore skips node_order_idx) is not a candidate
  t := format('SELECT o.seq, o.node FROM public.sort_key o WHERE o.key = kk.id AND o.kind = %L AND o.field = %L AND o.state = 0'
              ' AND EXISTS (SELECT 1 FROM public.node v WHERE v.id = o.node)', k, f);
  FOR i IN SELECT a FROM jsonb_array_elements(public.core_order_items(w)) a LOOP
    IF public.core_order_eq(i) = f THEN   -- a set: its strings by v, its numbers by x
      SELECT string_agg(DISTINCT format('%L', y #>> '{}'), ', ') FILTER (WHERE jsonb_typeof(y) = 'string'),
             string_agg(DISTINCT format('%L', left(y #>> '{}', 200)), ', ') FILTER (WHERE jsonb_typeof(y) = 'string'),
             string_agg(DISTINCT format('%s', y::numeric), ', ') FILTER (WHERE jsonb_typeof(y) = 'number') INTO ls, lp, lx
        FROM jsonb_array_elements(CASE WHEN i ? 'any' THEN i -> 'any' ELSE jsonb_build_array(i) END) e(x),
             jsonb_array_elements(CASE WHEN e.x ->> 'op' = 'in' THEN e.x -> 'value' ELSE jsonb_build_array(e.x -> 'value') END) y;
      t := t || ' AND (' || concat_ws(' OR ', CASE WHEN ls IS NOT NULL THEN 'o.is_text AND left(o.v, 200) IN (' || lp || ') AND o.v IN (' || ls || ')' END,
                                             CASE WHEN lx IS NOT NULL THEN 'o.x IN (' || lx || ')' END) || ')';
      CONTINUE;
    END IF;
    CONTINUE WHEN NOT public.core_order_bounds(i) OR i ? 'all' OR i ? 'any' OR i ->> 'path' <> 'record.' || f;
    o := i ->> 'op'; v := i -> 'value'; op := CASE o WHEN 'lt' THEN '<' WHEN 'le' THEN '<=' WHEN 'gt' THEN '>' ELSE '>=' END;
    t := t || CASE o
      WHEN 'past' THEN format(tm || '<= %s', now_s)
      WHEN 'future' THEN format(tm || '> %s', now_s)
      WHEN 'past_within' THEN format(tm || '<= %s' || tm || '>= %s', now_s, now_s - v::numeric)
      WHEN 'future_within' THEN format(tm || '> %s' || tm || '<= %s', now_s, now_s + v::numeric)
      ELSE CASE WHEN jsonb_typeof(v) = 'string'
                THEN format(' AND o.is_text AND left(o.v, 200) %s= %L AND o.v %s %L', left(op, 1), left(v #>> '{}', 200), op, v #>> '{}')
                ELSE format(' AND o.x %s %s', op, v::numeric) END END;
  END LOOP;
  t := t || CASE WHEN below IS NULL THEN '' WHEN up THEN format(' AND o.seq > %s', below) ELSE format(' AND o.seq < %s', below) END
       || CASE WHEN up THEN ' ORDER BY o.seq' ELSE ' ORDER BY o.seq DESC' END || format(' LIMIT %s', greatest(coalesce(n, 1), 1));
  t := 'SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest($1) kk(id), LATERAL (' || t || ') y'
       || CASE WHEN up THEN ' ORDER BY y.seq' ELSE ' ORDER BY y.seq DESC' END || format(' LIMIT %s', greatest(coalesce(n, 1), 1));
  RETURN QUERY EXECUTE t USING ks;
END$$;
