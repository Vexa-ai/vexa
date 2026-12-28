-- The words of a record and the keys it is found under: what search_doc (reading/search-doc.sql) is made of.
SET ROLE core_owner;

-- A term: the body lower-cased, split on anything that is not a letter, a digit or _, each word once. Words over 100 characters are left
-- out: nobody searches for them.
CREATE FUNCTION core_terms(b text) RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE AS
  $$ SELECT ARRAY(SELECT DISTINCT t FROM unnest(regexp_split_to_array(lower(coalesce(b, '')), '[^[:alnum:]_]+')) t WHERE t <> '' AND length(t) <= 100) $$;

-- Every term of a body: its words, then '#all', and '#kind:<kind>' when the body is a JSON object whose kind is a string of 1 to 94
-- characters. The body is parsed once (OFFSET 0 keeps b2_json from being inlined into each use).
CREATE FUNCTION core_index_terms(b text) RETURNS text[] LANGUAGE sql STABLE PARALLEL SAFE AS
  $$ SELECT public.core_terms(b) || CASE WHEN jsonb_typeof(x.j -> 'kind') = 'string' AND length(x.j ->> 'kind') BETWEEN 1 AND 94
                                         THEN ARRAY['#all', '#kind:' || (x.j ->> 'kind')] ELSE ARRAY['#all'] END
       FROM (SELECT public.b2_json(b) AS j OFFSET 0) x $$;

-- The keys of a record: every holder of a see or change link to it, and every collection it is in, at any depth. A key is where a right
-- sits, never who receives it: sharing a collection of 100,000 records with a group changes the row of the collection alone. A key is a
-- candidate, never a right: whether a grant is still in force is judged by core_access at the moment of reading, so a key stays while
-- its link stands and goes with it, and no clock has to move keys when a grant runs out.
CREATE FUNCTION core_search_keys(n uuid) RETURNS uuid[] LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(SELECT a.src FROM public.link a WHERE a.dst = n AND a.kind BETWEEN 2 AND 3
               UNION SELECT c.anc FROM public.closure c WHERE c.node = n AND c.kind = 5)
$$;

-- Whether k is one of the keys of record n (core_search_keys), by one probe each, never the whole list.
CREATE FUNCTION core_is_key(k uuid, n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.link a WHERE a.src = k AND a.dst = n AND a.kind BETWEEN 2 AND 3)
      OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = n AND c.anc = k AND c.kind = 5)
$$;

-- The search table: one row a record, search_doc(node, seq, keys, words). Made from the records, written only by the database.
--
-- keys are what core_search_keys gives (the holders of a see or change link, and every collection the record is in, at any depth);
-- words are the numbers of the terms of its body (core_index_terms), each made from the word itself (core_search_words), so no table of words is
-- shared between writers. One GIN index over both: a find asks for rows whose keys meet the caller's and whose words hold every word
-- asked, so it reads the caller's matches and nobody else's.
--
-- A record's row is its own lock: a writer makes the row if it is missing, locks it, and only then reads the record's links and body.
-- It does so once a record, when its transaction commits, however many links of the record that transaction changed; the records are
-- taken in the order of their ids. So two writers wait for each other only when they change the same record, and only while they
-- commit. A record with no key has empty keys, which no find meets.
--
-- A list of candidates, never an authority: whoever reads it ends with the access check (core_access).
SET ROLE core_owner;

CREATE TABLE search_doc (
  node  uuid PRIMARY KEY,          -- the record; its row goes when it goes (search_doc_gone)
  seq   bigint NOT NULL,           -- the record's seq: newest first
  keys  uuid[] NOT NULL,           -- sorted; empty while the record has no key
  words bigint[] NOT NULL          -- sorted
);
CREATE INDEX search_doc_find ON search_doc USING gin (keys, words) WITH (fastupdate = on);
ALTER TABLE search_doc ENABLE ROW LEVEL SECURITY;   -- no policy: only the owner's functions read it
ALTER TABLE search_doc FORCE ROW LEVEL SECURITY;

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
    SELECT x.id, x.seq, public.core_search_doc_keys(n), public.core_search_words(public.core_index_terms(x.body))
      FROM public.node x WHERE x.id = n
    ON CONFLICT (node) DO NOTHING;
    IF FOUND OR NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = n) THEN RETURN; END IF;
  END IF;
  PERFORM 1 FROM public.search_doc d WHERE d.node = n FOR UPDATE;
  SELECT x.seq, x.body INTO r FROM public.node x WHERE x.id = n;
  IF NOT FOUND THEN DELETE FROM public.search_doc d WHERE d.node = n; RETURN; END IF;
  IF whole THEN
    UPDATE public.search_doc d SET seq = r.seq, keys = public.core_search_doc_keys(n),
                                   words = public.core_search_words(public.core_index_terms(r.body))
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

-- A body changes: the whole row. A record goes: its row goes.
CREATE FUNCTION search_doc_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN DELETE FROM public.search_doc d WHERE d.node = OLD.id;
  ELSE PERFORM public.core_search_doc_due(NEW.id, true); END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER node_search_doc AFTER UPDATE ON node FOR EACH ROW
  WHEN (OLD.body IS DISTINCT FROM NEW.body)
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

-- ---- Reading it
-- The first n records under one of the keys ks that hold every term of ts, past `below` in seq order (up: ascending, else newest
-- first). The function may use no plan but bitmaps (the settings below), so neither a scan of the whole table nor a walk of it in seq
-- order is a plan it can take, whatever the planner's numbers say. Its price: the GIN entries of the caller's matches, then the n it
-- answers fetched and kept in a top-n sort, never every match sorted and fetched whole.
CREATE FUNCTION core_find_doc(ks uuid[], ts text[], below bigint, up boolean, n int)
RETURNS TABLE (seq bigint, node uuid) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off
SET enable_seqscan = off SET enable_indexscan = off SET enable_indexonlyscan = off SET enable_tidscan = off AS $$
#variable_conflict use_column
DECLARE ws bigint[] := public.core_search_words(ts);
BEGIN
  RETURN QUERY
    SELECT d.seq, d.node FROM public.search_doc d
     WHERE d.keys && ks AND d.words @> ws AND (below IS NULL OR CASE WHEN up THEN d.seq > below ELSE d.seq < below END)
     ORDER BY CASE WHEN up THEN d.seq ELSE -d.seq END LIMIT n;
END$$;

-- ---- Made again from the truth, and checked against it
-- What the rows would be, made from the records as they are (those with ids from lo to hi; no bound: all): a record with no key has
-- none. The bounds are a range of the primary key, so a plan made once for any bounds reads only that range.
CREATE FUNCTION core_search_doc_rebuilt(lo uuid DEFAULT NULL, hi uuid DEFAULT NULL)
RETURNS TABLE (node uuid, seq bigint, keys uuid[], words bigint[]) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.id, n.seq, k.ks, public.core_search_words(public.core_index_terms(n.body))
    FROM public.node n, LATERAL (SELECT public.core_search_doc_keys(n.id) AS ks) k
   WHERE n.id BETWEEN coalesce(lo, '00000000-0000-0000-0000-000000000000') AND coalesce(hi, 'ffffffff-ffff-ffff-ffff-ffffffffffff') AND cardinality(k.ks) > 0
$$;

-- How many rows differ from the truth; a row with empty keys stands for no row.
CREATE FUNCTION core_search_doc_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*)
    FROM public.core_search_doc_rebuilt() r FULL JOIN (SELECT * FROM public.search_doc x WHERE cardinality(x.keys) > 0) d ON d.node = r.node
   WHERE (d.node, d.seq, d.keys, d.words) IS DISTINCT FROM (r.node, r.seq, r.keys, r.words)
$$;

-- Emptied and made again, as the register says (operating/made.sql): only from core_made_rebuild, with the door shut, so it takes no
-- lock. The records are read 500 at a time by id only to bound memory. It does not ask the check first: that would make every row twice.
-- Answers the rows it made.
CREATE FUNCTION core_search_doc_rebuild() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint := 0; i bigint; ns uuid[]; past uuid;
BEGIN
  DELETE FROM public.search_doc;
  LOOP
    ns := ARRAY(SELECT x.id FROM public.node x WHERE past IS NULL OR x.id > past ORDER BY x.id LIMIT 500);
    EXIT WHEN cardinality(ns) = 0;
    INSERT INTO public.search_doc (node, seq, keys, words) SELECT r.* FROM public.core_search_doc_rebuilt(ns[1], ns[cardinality(ns)]) r;
    GET DIAGNOSTICS i = ROW_COUNT; c := c + i;
    past := ns[cardinality(ns)];
  END LOOP;
  RETURN c;
END$$;
