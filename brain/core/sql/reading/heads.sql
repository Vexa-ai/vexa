-- The head of each record: its kind and size, kept beside its body.
SET ROLE core_owner;

-- ---- node_head: a body's kind and size, kept beside it
-- A read that needs no body does not open it. Every node has exactly one head, written by the trigger; kind is what b2_json reads, and
-- NULL when the body is not a JSON object.
CREATE TABLE node_head (
  node  uuid PRIMARY KEY,
  kind  text,
  bytes integer NOT NULL,
  at    timestamptz NOT NULL,
  seq   bigint NOT NULL
);
REVOKE ALL ON node_head FROM PUBLIC;
CREATE INDEX node_head_kind_at ON public.node_head (kind, at, seq) WHERE kind IS NOT NULL;

-- A record written before this table has no head until the fill below, once it is switched on, reaches it. The
-- setting node_head_filled says that none is left. A new database has it from the start.
INSERT INTO public.core_setting (key, value) VALUES ('node_head_filled', 'true');
CREATE FUNCTION core_heads_filled() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'node_head_filled') $$;

-- What a read by kind reads: every record's head, and one made on the spot for a record that has none, found by the kind its body names. A
-- body that holds an escape json may not read stands in the index under '', and its kind is read the slower way. Once the fill is done the
-- other two parts are not entered.
CREATE INDEX node_b2_kind ON node ((CASE WHEN body IS JSON OBJECT AND body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN body::json->>'kind' WHEN body IS JSON OBJECT THEN '' END))
  WHERE (CASE WHEN body IS JSON OBJECT AND body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN body::json->>'kind' WHEN body IS JSON OBJECT THEN '' END) IS NOT NULL;
CREATE VIEW record_head AS
  SELECT h.node, h.kind, h.bytes, h.at, h.seq FROM public.node_head h
  UNION ALL
  SELECT n.id, CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END,
         octet_length(n.body), n.at, n.seq FROM public.node n
   WHERE NOT (SELECT public.core_heads_filled()) AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id)
     AND (CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END) IS DISTINCT FROM ''
  UNION ALL
  SELECT n.id, public.b2_json(n.body) ->> 'kind', octet_length(n.body), n.at, n.seq FROM public.node n
   WHERE NOT (SELECT public.core_heads_filled()) AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id)
     AND (CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END) = '';
REVOKE ALL ON record_head FROM PUBLIC;
-- The kind of one record, as record_head gives it, read by its id: a read that knows the ids asks this, and does not read, for each id, every
-- record without a head whose text the kind index cannot read. Once the fill is done it reads the head alone.
CREATE FUNCTION core_kind_of(x uuid) RETURNS text LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN h.node IS NOT NULL THEN h.kind
              WHEN NOT public.core_heads_filled() THEN (SELECT public.b2_json(n.body) ->> 'kind' FROM public.node n WHERE n.id = x) END
    FROM (SELECT x AS id) v LEFT JOIN public.node_head h ON h.node = v.id
$$;
-- A body that is not a JSON object has no kind, and one that starts like an object but does not parse has none either, as b2_json reads it.
CREATE FUNCTION node_head_set() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text;
BEGIN
  IF TG_OP = 'DELETE' THEN
    DELETE FROM public.node_head WHERE node = OLD.id;
    RETURN NULL;
  END IF;
  BEGIN
    k := CASE WHEN left(ltrim(NEW.body), 1) = '{' THEN NEW.body::jsonb ->> 'kind' END;
  EXCEPTION WHEN data_exception THEN
    k := NULL;
  END;
  INSERT INTO public.node_head (node, kind, bytes, at, seq) VALUES (NEW.id, k, octet_length(NEW.body), NEW.at, NEW.seq)
    ON CONFLICT (node) DO UPDATE SET kind = EXCLUDED.kind, bytes = EXCLUDED.bytes, at = EXCLUDED.at, seq = EXCLUDED.seq;
  RETURN NULL;
END$$;
CREATE TRIGGER node_head_set AFTER INSERT OR UPDATE OR DELETE ON node FOR EACH ROW EXECUTE FUNCTION node_head_set();

-- The heads of these nodes, those the caller may see. A node with no head is not returned.
CREATE FUNCTION core_node_heads(ids uuid[]) RETURNS TABLE (node uuid, kind text, bytes integer) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT h.node, h.kind, h.bytes FROM public.node_head h WHERE h.node = ANY (ids) AND public.core_may_see(h.node) $$;


-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_node_heads(uuid[])
 TO core_app;

CREATE FUNCTION core_node_head_rebuilt() RETURNS TABLE (node uuid, kind text, bytes integer, at timestamptz, seq bigint) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.id, public.b2_json(n.body) ->> 'kind', octet_length(n.body), n.at, n.seq FROM public.node n
$$;
CREATE FUNCTION core_node_head_diff() RETURNS TABLE (node uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.node, h.node), CASE WHEN h.node IS NULL THEN 'missing' WHEN r.node IS NULL THEN 'no such record' ELSE 'differs' END
    FROM public.core_node_head_rebuilt() r FULL JOIN public.node_head h ON h.node = r.node
   WHERE (h.node, h.kind, h.bytes, h.at, h.seq) IS DISTINCT FROM (r.node, r.kind, r.bytes, r.at, r.seq)
$$;
-- A head the fill has not made yet is no fault.
CREATE FUNCTION core_node_head_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_node_head_diff() d WHERE d.what <> 'missing' OR public.core_heads_filled() $$;
CREATE FUNCTION core_node_head_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  LOCK TABLE public.node IN SHARE ROW EXCLUSIVE MODE;   -- reads go on, writes wait
  CREATE TEMP TABLE core_node_head_rb ON COMMIT DROP AS SELECT d.node FROM public.core_node_head_diff() d;
  DELETE FROM public.node_head h USING pg_temp.core_node_head_rb d WHERE h.node = d.node;
  INSERT INTO public.node_head (node, kind, bytes, at, seq)
    SELECT r.* FROM public.core_node_head_rebuilt() r WHERE r.node IN (SELECT d.node FROM pg_temp.core_node_head_rb d);
  SELECT count(*) INTO c FROM pg_temp.core_node_head_rb;
  DROP TABLE pg_temp.core_node_head_rb;
  RETURN c;
END$$;

-- ---- The fill, for a database with records older than their heads
-- It never starts by itself. Whoever runs the database switches it on (core_head_fill_start) and off (core_head_fill_stop); the application may
-- do neither. While it is on, core_search_drain, which runs all the time, goes on with it. Each head it writes is named in head_fill_made in the
-- same transaction, and each kind it opens for sorting too, so that core_head_fill_undo takes back what it wrote and nothing else.
CREATE TABLE head_fill_made (
  node  uuid PRIMARY KEY,
  head  boolean NOT NULL,          -- the fill wrote this record's head
  sorts text                       -- the kind of this Type, when the fill opened it for sorting
);
REVOKE ALL ON head_fill_made FROM PUBLIC;
ALTER TABLE head_fill_made ENABLE ROW LEVEL SECURITY;

CREATE FUNCTION core_head_fill_start() RETURNS void LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.core_setting (key, value) VALUES ('node_head_fill', 'true') ON CONFLICT (key) DO NOTHING $$;
CREATE FUNCTION core_head_fill_stop() RETURNS void LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  DELETE FROM public.core_setting WHERE key = 'node_head_fill' $$;
-- How far it is. left: the records without a head
CREATE FUNCTION core_head_fill_state() RETURNS TABLE (running boolean, filled boolean, made bigint, "left" bigint) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'node_head_fill'), public.core_heads_filled(), (SELECT count(*) FROM public.head_fill_made m WHERE m.head),
         (SELECT count(*) FROM public.node n WHERE NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id)) $$;

-- 500 at a time, fewer when their bodies are large, for about ms milliseconds. A record that is being written is left for the next call. The
-- share lock keeps a record from being deleted between its reading and its head. A call that finds none left writes the setting node_head_filled, and gives each kind whose Type
-- lists fields to sort by its place in sort_kind (reading/index-fields.sql). Returns the heads it wrote.
CREATE FUNCTION core_head_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; i bigint; last uuid; none_left boolean := false;
BEGIN
  IF NOT public.core_fill_may(held => false) THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  IF public.core_heads_filled() THEN RETURN 0; END IF;
  PERFORM 1 FROM public.core_setting s WHERE s.key = 'node_head_fill' FOR SHARE;     -- who switches it off waits for this call, and then it is off
  IF NOT FOUND THEN RETURN 0; END IF;
  -- on from the last one written; at the end once more from the first, for those that were passed over
  SELECT m.node INTO last FROM public.head_fill_made m WHERE m.head ORDER BY m.node DESC LIMIT 1;
  LOOP
    WITH made AS (
      INSERT INTO public.node_head (node, kind, bytes, at, seq)
        SELECT n.id, public.b2_json(n.body) ->> 'kind', octet_length(n.body), n.at, n.seq
          FROM (SELECT y.*, sum(pg_column_size(y.body)) OVER (ORDER BY y.id) - pg_column_size(y.body) AS before
                  FROM (SELECT x.id, x.body, x.at, x.seq FROM public.node x WHERE NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = x.id)
                           AND (last IS NULL OR x.id > last) ORDER BY x.id LIMIT 500 FOR SHARE OF x SKIP LOCKED) y) n
         WHERE n.before < 4000000
        ON CONFLICT (node) DO NOTHING RETURNING node_head.node),
    named AS (INSERT INTO public.head_fill_made (node, head) SELECT m.node, true FROM made m ON CONFLICT (node) DO UPDATE SET head = true RETURNING node)
    SELECT count(*), coalesce((SELECT n.node FROM named n ORDER BY n.node DESC LIMIT 1), last) INTO i, last FROM named;
    c := c + i;
    IF i > 0 THEN
      IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
    ELSE   -- the end is looked at whatever the time: a call that has none left must reach it too
      none_left := NOT EXISTS (SELECT 1 FROM public.node n WHERE NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id));
      EXIT WHEN none_left OR last IS NULL;
      last := NULL;
    END IF;
  END LOOP;
  IF none_left THEN
    WITH t AS (SELECT n.id, public.core_order_type(n.id, b.r) AS kind, public.core_order_list(b.r) AS fields
                 FROM (SELECT x.id, x.body FROM public.node_head h JOIN public.node x ON x.id = h.node WHERE h.kind = 'Type'
                        ORDER BY x.id FOR SHARE OF x) n, LATERAL (SELECT public.b2_json(n.body) AS r) b),
         opened AS (INSERT INTO public.sort_kind (kind, fields) SELECT t.kind, t.fields FROM t WHERE t.kind IS NOT NULL AND cardinality(t.fields) > 0
                      ON CONFLICT (kind) DO NOTHING RETURNING sort_kind.kind)
    INSERT INTO public.head_fill_made (node, head, sorts) SELECT DISTINCT ON (t.id) t.id, false, t.kind FROM t JOIN opened o ON o.kind = t.kind
      ON CONFLICT (node) DO UPDATE SET sorts = EXCLUDED.sorts;
    INSERT INTO public.core_setting (key, value) VALUES ('node_head_filled', 'true') ON CONFLICT (key) DO NOTHING;
  END IF;
  RETURN c;
END$$;

-- The way back: the heads the fill wrote go, with the kinds it opened for sorting and their entries, and it is off. The records are not
-- touched, and every read finds them by their body again. Returns the heads it took.
CREATE FUNCTION core_head_fill_undo() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  LOCK TABLE public.node IN SHARE ROW EXCLUSIVE MODE;   -- reads go on, writes wait
  PERFORM public.core_head_fill_stop();
  IF NOT EXISTS (SELECT 1 FROM public.head_fill_made) THEN RETURN 0; END IF;
  DELETE FROM public.core_setting WHERE key = 'node_head_filled';
  PERFORM public.core_order_drop(ARRAY(SELECT m.sorts FROM public.head_fill_made m WHERE m.sorts IS NOT NULL ORDER BY m.sorts));
  DELETE FROM public.node_head h USING public.head_fill_made m WHERE h.node = m.node AND m.head;
  GET DIAGNOSTICS c = ROW_COUNT;
  DELETE FROM public.head_fill_made;
  RETURN c;
END$$;
