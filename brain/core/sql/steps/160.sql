-- What         search gets a table of one row a record (search_doc), written beside search_idx and read by nobody yet
-- Rows         three tables are new and empty: search_doc, search_doc_fill, search_doc_due. No row that is there is written, changed or
--              deleted. The leader's fill makes the rows of the records already there, a batch at a time, from its first call
-- Access       nobody sees more or less: the new tables have no policy and no grant to the application, and nothing reads them yet
-- Way back     the program of step 159, as it was, on this database: it reads search_idx, which every writer still writes
-- from_sql: d982f064b3fff58b
-- compat_min: 56
SET ROLE core_owner;

CREATE TABLE search_doc (
  node  uuid PRIMARY KEY,          -- the record; its row goes when it goes (search_doc_gone)
  seq   bigint NOT NULL,           -- the record's seq: newest first
  keys  uuid[] NOT NULL,           -- sorted; empty while the record has no key
  words bigint[] NOT NULL          -- sorted
);
CREATE INDEX search_doc_find ON search_doc USING gin (keys, words) WITH (fastupdate = on);
CREATE INDEX search_doc_seq ON search_doc (seq);
ALTER TABLE search_doc ENABLE ROW LEVEL SECURITY;   -- no policy: only the owner's functions read it
ALTER TABLE search_doc FORCE ROW LEVEL SECURITY;

-- The fill's place. No row: the fill has not started; its first call makes the row. upto: the last record it covered (by id); done: every record older than the writers
-- has its row; stopped: whoever runs the database held it (core_search_doc_fill_on).
CREATE TABLE search_doc_fill (
  one     boolean PRIMARY KEY DEFAULT true CHECK (one),
  upto    uuid,
  done    boolean NOT NULL DEFAULT false,
  stopped boolean NOT NULL DEFAULT false
);
ALTER TABLE search_doc_fill ENABLE ROW LEVEL SECURITY;
ALTER TABLE search_doc_fill FORCE ROW LEVEL SECURITY;

-- The records an open transaction changed, each once; their rows are written when it commits (search_doc_due_put), and the rows
-- here go with them. whole: the words too.
CREATE TABLE search_doc_due (
  tx    xid8 NOT NULL DEFAULT pg_current_xact_id(),
  node  uuid NOT NULL,
  whole boolean NOT NULL,
  PRIMARY KEY (tx, node)
);
ALTER TABLE search_doc_due ENABLE ROW LEVEL SECURITY;
ALTER TABLE search_doc_due FORCE ROW LEVEL SECURITY;

-- ---- Words and keys
-- The numbers of the terms ts, sorted: 64 bits of a hash of each word. Two words with one number would make a record holding one of
-- them a candidate for a find of the other; the access check after it still decides what the caller sees.
CREATE FUNCTION core_search_words(ts text[]) RETURNS bigint[] LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS
  $$ SELECT ARRAY(SELECT DISTINCT hashtextextended(t, 0) FROM unnest(ts) t ORDER BY 1) $$;

CREATE FUNCTION core_search_doc_keys(n uuid) RETURNS uuid[] LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS
  $$ SELECT ARRAY(SELECT k FROM unnest(public.core_search_keys(n)) k ORDER BY k) $$;

-- ---- The writers
-- The row of record n, written as the record is now. A record with no row gets it whole in one insert. Otherwise the row is locked
-- first; the next statements read what is committed then, so the last of two writers of one record sees the other's links (one that
-- made the row waits for the other's insert and then takes this way). whole: the words too; else only the keys.
CREATE FUNCTION core_search_doc_put(n uuid, whole boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; ks uuid[];
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.search_doc d WHERE d.node = n) THEN
    INSERT INTO public.search_doc (node, seq, keys, words)
    SELECT x.id, x.seq, public.core_search_doc_keys(n), public.core_search_words(public.core_kept_terms(x.body, x."by"))
      FROM public.node x WHERE x.id = n
    ON CONFLICT (node) DO NOTHING;
    IF FOUND OR NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = n) THEN RETURN; END IF;
  END IF;
  PERFORM 1 FROM public.search_doc d WHERE d.node = n FOR UPDATE;
  SELECT x.seq, x.body, x."by" AS writer INTO r FROM public.node x WHERE x.id = n;
  IF NOT FOUND THEN DELETE FROM public.search_doc d WHERE d.node = n; RETURN; END IF;
  IF whole THEN
    UPDATE public.search_doc d SET seq = r.seq, keys = public.core_search_doc_keys(n),
                                   words = public.core_search_words(public.core_kept_terms(r.body, r.writer))
     WHERE d.node = n;
  ELSE
    ks := public.core_search_doc_keys(n);
    UPDATE public.search_doc d SET keys = ks WHERE d.node = n AND d.keys IS DISTINCT FROM ks;
  END IF;
END$$;

-- Record n is due at the commit of this transaction; whole once any change of it asks for the words.
CREATE FUNCTION core_search_doc_due(n uuid, whole boolean) RETURNS void LANGUAGE sql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.search_doc_due (node, whole) VALUES (n, whole)
  ON CONFLICT (tx, node) DO UPDATE SET whole = true WHERE excluded.whole AND NOT public.search_doc_due.whole
$$;

-- At the commit: every record this transaction made due, in the order of their ids. The first call does them all; a later one
-- finds its own row gone and does nothing, unless the record was made due again since.
CREATE FUNCTION search_doc_due_put() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.search_doc_due d WHERE d.tx = NEW.tx AND d.node = NEW.node) THEN RETURN NULL; END IF;
  FOR r IN SELECT d.node, d.whole FROM public.search_doc_due d WHERE d.tx = pg_current_xact_id() ORDER BY d.node LOOP
    PERFORM public.core_search_doc_put(r.node, r.whole);
  END LOOP;
  DELETE FROM public.search_doc_due d WHERE d.tx = pg_current_xact_id();
  RETURN NULL;
END$$;

-- A body, its writer or its seq changes: the whole row. A record goes: its row goes.
CREATE FUNCTION search_doc_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN DELETE FROM public.search_doc d WHERE d.node = OLD.id;
  ELSE PERFORM public.core_search_doc_due(NEW.id, true); END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER node_search_doc AFTER UPDATE ON node FOR EACH ROW
  WHEN (OLD.body IS DISTINCT FROM NEW.body OR OLD.by IS DISTINCT FROM NEW.by OR OLD.seq IS DISTINCT FROM NEW.seq)
  EXECUTE FUNCTION search_doc_node();
CREATE TRIGGER search_doc_gone AFTER DELETE ON node FOR EACH ROW EXECUTE FUNCTION search_doc_node();
CREATE CONSTRAINT TRIGGER search_doc_due_put AFTER INSERT ON search_doc_due DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION search_doc_due_put();

-- A see or change link is made or removed: the keys of the record it opens.
CREATE FUNCTION search_doc_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_search_doc_due(CASE WHEN TG_OP = 'DELETE' THEN OLD.dst ELSE NEW.dst END, false);
  RETURN NULL;
END$$;
CREATE TRIGGER link_search_doc_i AFTER INSERT ON link FOR EACH ROW WHEN (NEW.kind IN (2, 3)) EXECUTE FUNCTION search_doc_link();
CREATE TRIGGER link_search_doc_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (2, 3)) EXECUTE FUNCTION search_doc_link();

-- A record is filed into or out of a collection, at any depth: the keys of every record whose collections changed.
CREATE FUNCTION search_doc_in() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_search_doc_due(x.node, false) FROM (SELECT DISTINCT node FROM moved WHERE kind = 5) x;
  RETURN NULL;
END$$;
CREATE TRIGGER closure_search_doc_i AFTER INSERT ON closure REFERENCING NEW TABLE AS moved FOR EACH STATEMENT EXECUTE FUNCTION search_doc_in();
CREATE TRIGGER closure_search_doc_d AFTER DELETE ON closure REFERENCING OLD TABLE AS moved FOR EACH STATEMENT EXECUTE FUNCTION search_doc_in();

-- ---- The fill
-- The rows of records older than the writers: the next `lim` records by id. A record whose row a writer holds is passed over: that
-- writer writes it. One fill at a time (the fill's own row, locked). Answers the records it covered, 0 when stopped or another fill
-- runs, NULL once done; then each call only moves the index's waiting list into the index. The API's change listener runs it with no
-- caller; a caller may only be the worker or the operator, since the answer counts records.
CREATE OR REPLACE FUNCTION core_search_doc_fill(lim int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
SET lock_timeout = '200ms' AS $$
DECLARE f record; ns uuid[]; n uuid; me uuid := nullif(current_setting('core.caller', true), '')::uuid;
BEGIN
  IF me IS NOT NULL AND me IS DISTINCT FROM public.core_worker() AND NOT public.core_is_operator(me) THEN
    RAISE EXCEPTION 'the search table is filled by the server, the worker or the operator only' USING ERRCODE = '42501';
  END IF;
  IF NOT public.core_fill_may() THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  INSERT INTO public.search_doc_fill (one) VALUES (true) ON CONFLICT DO NOTHING;
  SELECT * INTO f FROM public.search_doc_fill FOR UPDATE SKIP LOCKED;
  IF NOT FOUND OR coalesce(lim, 0) < 1 THEN RETURN 0; END IF;
  IF f.done THEN PERFORM gin_clean_pending_list('public.search_doc_find'::regclass); RETURN NULL; END IF;
  IF f.stopped THEN RETURN 0; END IF;
  ns := ARRAY(SELECT x.id FROM public.node x WHERE f.upto IS NULL OR x.id > f.upto ORDER BY x.id LIMIT lim);
  INSERT INTO public.search_doc (node, seq, keys, words) SELECT y.id, 0, '{}', '{}' FROM unnest(ns) y(id) ORDER BY 1 ON CONFLICT (node) DO NOTHING;
  FOR n IN SELECT d.node FROM public.search_doc d WHERE d.node = ANY (ns) ORDER BY d.node FOR UPDATE SKIP LOCKED LOOP
    PERFORM public.core_search_doc_put(n, true);
  END LOOP;
  UPDATE public.search_doc_fill SET upto = ns[cardinality(ns)], done = coalesce(cardinality(ns), 0) < lim;
  RETURN coalesce(cardinality(ns), 0);
EXCEPTION WHEN lock_not_available THEN RETURN 0;   -- an open write holds a row: the next visit goes on
END$$;

-- Whoever runs the database holds the fill (false) or lets it go on (true); the application may do neither.
CREATE FUNCTION core_search_doc_fill_on(go boolean) RETURNS void LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.search_doc_fill (one, stopped) VALUES (true, NOT go) ON CONFLICT (one) DO UPDATE SET stopped = NOT go $$;

-- ---- Upkeep
-- What the rows would be, made from the records as they are: a record with no key has none.
CREATE FUNCTION core_search_doc_rebuilt() RETURNS TABLE (node uuid, seq bigint, keys uuid[], words bigint[]) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.id, n.seq, k.ks, public.core_search_words(public.core_kept_terms(n.body, n.by))
    FROM public.node n, LATERAL (SELECT public.core_search_doc_keys(n.id) AS ks) k
   WHERE cardinality(k.ks) > 0
$$;

-- A row with empty keys stands for no row.
CREATE FUNCTION core_search_doc_diff() RETURNS TABLE (node uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.node, d.node), CASE WHEN d.node IS NULL THEN 'missing' WHEN r.node IS NULL THEN 'extra' ELSE 'differs' END
    FROM public.core_search_doc_rebuilt() r FULL JOIN (SELECT * FROM public.search_doc x WHERE cardinality(x.keys) > 0) d ON d.node = r.node
   WHERE (d.node, d.seq, d.keys, d.words) IS DISTINCT FROM (r.node, r.seq, r.keys, r.words)
$$;

-- A row the fill has not made yet is no fault.
CREATE FUNCTION core_search_doc_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_search_doc_diff() d
   WHERE d.what <> 'missing' OR EXISTS (SELECT 1 FROM public.search_doc_fill f WHERE f.done)
$$;

-- Each faulty row is written again under its own lock, as a writer would. Afterwards the fill counts as done.
CREATE FUNCTION core_search_doc_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint; n uuid;
BEGIN
  CREATE TEMP TABLE core_search_doc_rb ON COMMIT DROP AS SELECT d.node FROM public.core_search_doc_diff() d;
  FOR n IN SELECT r.node FROM pg_temp.core_search_doc_rb r ORDER BY 1 LOOP PERFORM public.core_search_doc_put(n, true); END LOOP;
  SELECT count(*) INTO c FROM pg_temp.core_search_doc_rb;
  DROP TABLE pg_temp.core_search_doc_rb;
  INSERT INTO public.search_doc_fill (one, done) VALUES (true, true) ON CONFLICT (one) DO UPDATE SET done = true, upto = NULL;
  RETURN c;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_search_doc_fill(int) TO core_app;

-- the two tables' class
CREATE OR REPLACE FUNCTION core_table_class() RETURNS TABLE (name text, class text, ends text) LANGUAGE sql IMMUTABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT * FROM (VALUES
  ('node', 'truth', 'never'),
  ('link', 'truth', 'never'),
  ('link_member', 'truth', 'never'),
  ('link_grant', 'truth', 'never'),
  ('link_other', 'truth', 'never'),
  ('fact', 'truth', 'never'),
  ('core_reserved_source', 'now', 'never'),
  ('closure', 'made', 'made again'),
  ('core_creator', 'now', 'with its record'),
  ('core_setting', 'now', 'never'),
  ('node_end', 'made', 'made again'),
  ('core_carry', 'work', 'after a term'),
  ('core_operator_id', 'now', 'never'),
  ('core_pass', 'work', 'after a term'),
  ('core_declared_right', 'now', 'with its record'),
  ('core_declared_node', 'now', 'with its record'),
  ('core_sweeping', 'work', 'after a term'),
  ('lapse_sweep', 'work', 'after a term'),
  ('core_write_row', 'now', 'never'),
  ('core_write_decision', 'now', 'never'),
  ('durable_mark', 'work', 'after a term'),
  ('core_worker_id', 'now', 'never'),
  ('run', 'work', 'after a term'),
  ('run_kept', 'work', 'after a term'),
  ('landed', 'made', 'made again'),
  ('landed_kind', 'made', 'made again'),
  ('landed_decl', 'made', 'made again'),
  ('landed_hold', 'made', 'made again'),
  ('landed_name', 'made', 'made again'),       -- the names a package's Setups listed, kept while its row in landed stays
  ('core_write_rule_yes', 'now', 'never'),
  ('core_place', 'now', 'with its record'),
  ('core_boxes', 'now', 'with its record'),
  ('core_vouched', 'now', 'with its record'),
  ('node_head', 'made', 'made again'),
  ('head_fill_made', 'work', 'after a term'),
  ('cgrant', 'made', 'made again'),
  ('search_idx', 'made', 'made again'),
  ('core_search_fill', 'now', 'never'),
  ('search_doc', 'made', 'made again'),
  ('search_doc_fill', 'now', 'never'),
  ('search_doc_due', 'work', 'with its transaction'),  -- written and taken by the transaction that changed the record
  ('search_pending', 'work', 'after a term'),
  ('search_drain_at', 'now', 'never'),
  ('sort_entry', 'made', 'made again'),
  ('sort_kind', 'made', 'made again'),
  ('queue_open', 'work', 'after a term'),
  ('tool_session', 'work', 'after a term'),
  ('meter', 'made', 'never'),
  ('node_key', 'made', 'made again'),         -- an erase takes the row with the key record it is made from
  ('node_rev', 'made', 'made again'),         -- an erase takes the row with the edit record it is made from
  ('sort_key', 'made', 'made again'),         -- an erase takes a record's entries with the record
  ('sort_key_fill', 'made', 'made again'),    -- the place of a fill; it holds no record
  ('node_now', 'now', 'with its record'),     -- an erase takes the row with the record
  ('node_hand', 'now', 'with its record'),    -- an erase takes the rows with the record
  ('core_waits', 'work', 'with its transaction'),  -- the filing takes the row before its transaction ends
  ('consent_open', 'made', 'made again'),          -- an erase takes a person's rows with the person
  ('consent_used', 'work', 'after a term'),        -- uses older than eight days go
  ('run_due', 'made', 'made again'),               -- made from the automations and their runs
  ('run_stream', 'now', 'never'),                  -- the stream a brain was last restored on
  ('life_count', 'made', 'made again'),
  ('life_day', 'made', 'after a term'),
  ('life_delta', 'work', 'after a term'),
  ('change_in', 'work', 'after a term'),       -- taken by the sequencer
  ('change', 'made', 'after a term'),          -- a day's piece goes once every reader is past it
  ('change_default', 'made', 'after a term'),  -- stays empty while the pieces are made ahead
  ('change_top', 'now', 'never'),              -- the last position given
  ('event_in', 'made', 'after a term'),        -- let go after events_keep_days
  ('queue_item', 'made', 'made again'),        -- made from the queue's facts
  ('receipt', 'work', 'after a term'),         -- let go after answers_keep_days; an erase takes the answers of the record
  ('receipt_fill', 'now', 'never')             -- the place of a fill; it holds no record
  ) t(name, class, ends) $$;
