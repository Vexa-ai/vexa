-- The search index: search_idx(key, term, node, seq). Derived, written only by the database.
--
-- The key is where the grant sits, never who receives it. An entry exists when the node's body has the term and key either holds a see or
-- change link to the node (live or not: that is read at query time) or is a collection the node is in, at any depth. So sharing a
-- collection of 100,000 documents with a group writes the collection's own terms only.
--
-- The index is a list of candidates, never an authority: every reader ends with the access check, so a stale entry shows nothing.
--
-- Adding entries is slow for a long body, so a write only queues the pair (key, node) in search_pending, and the worker writes the
-- entries later (core_search_drain). The queue counts as the index: find reads it too, so a record is found as soon as it commits.
-- Removing is never queued: when a grant or a filing goes, its entries go in the same transaction. With no worker draining, the writers
-- write the entries themselves.
SET ROLE core_owner;

CREATE TABLE search_idx (
  key  uuid NOT NULL,
  term text NOT NULL,
  node uuid NOT NULL,
  seq  bigint,                      -- the node's seq: newest first within one term and key; NULL until the fill reaches an older entry
  PRIMARY KEY (key, term, node)
);
CREATE UNIQUE INDEX search_idx_seq ON public.search_idx (key, term, seq) INCLUDE (node) WHERE seq IS NOT NULL;
CREATE INDEX search_idx_node ON search_idx (node);   -- a node's entries, when it goes
ALTER TABLE search_idx ENABLE ROW LEVEL SECURITY;    -- no policy: only the owner's functions read it
ALTER TABLE search_idx FORCE ROW LEVEL SECURITY;

-- The fill's place: upto, the last node it covered (by id); done, every entry has its seq. A new database has nothing to fill.
CREATE TABLE core_search_fill (upto uuid, done boolean NOT NULL);
INSERT INTO core_search_fill (upto, done) VALUES (NULL, true);

-- One entry per (key, node) pair whose terms are still to be written; at: when it was first queued. The oldest are taken first.
CREATE TABLE search_pending (
  key  uuid NOT NULL,
  node uuid NOT NULL,
  at   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (key, node)
);
CREATE INDEX search_pending_at ON search_pending (at);
ALTER TABLE search_pending ENABLE ROW LEVEL SECURITY;
 ALTER TABLE search_pending FORCE ROW LEVEL SECURITY;
-- When the queue was last drained: one entry, written at most once every 5 s. The writers queue only while it is under 30 s old, so with
-- no worker draining they write the entries themselves.
CREATE TABLE search_drain_at (
  one boolean PRIMARY KEY DEFAULT true CHECK (one),
  at  timestamptz NOT NULL
);
ALTER TABLE search_drain_at ENABLE ROW LEVEL SECURITY;
 ALTER TABLE search_drain_at FORCE ROW LEVEL SECURITY;

-- ---- The terms of a body
-- What a term is: the body lower-cased, split on anything that is not a letter, a digit or _, each word once. Words over 100 characters are
-- left out: an index key has a size limit, and nobody searches for them.
CREATE FUNCTION core_terms(b text) RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE AS
  $$ SELECT ARRAY(SELECT DISTINCT t FROM unnest(regexp_split_to_array(lower(coalesce(b, '')), '[^[:alnum:]_]+')) t WHERE t <> '' AND length(t) <= 100) $$;

-- The derived terms of a body: '#all', and '#kind:<kind>' when the body is a JSON object whose kind is a string of 1 to 94 characters (with
-- '#kind:' that makes 100, the longest term). One expression with no FROM, so that it is inlined where it is read.
CREATE FUNCTION core_find_terms(b text) RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE WHEN jsonb_typeof(public.b2_json(b) -> 'kind') = 'string' AND length(public.b2_json(b) ->> 'kind') BETWEEN 1 AND 94
              THEN ARRAY['#all', '#kind:' || (public.b2_json(b) ->> 'kind')] ELSE ARRAY['#all'] END
$$;

-- Every term the index keeps for a body: its words, then the derived terms; exactly core_terms(b) || core_find_terms(b), with the body
-- parsed as JSON once. b2_json(b) is one column of a subquery kept apart by OFFSET 0: inlined into each use it would parse the body six
-- times. core_find_terms stays as it is: find's own reads keep it inlined.
CREATE FUNCTION core_index_terms(b text) RETURNS text[] LANGUAGE sql STABLE PARALLEL SAFE AS
  $$ SELECT public.core_terms(b) || CASE WHEN jsonb_typeof(x.j -> 'kind') = 'string' AND length(x.j ->> 'kind') BETWEEN 1 AND 94
                                         THEN ARRAY['#all', '#kind:' || (x.j ->> 'kind')] ELSE ARRAY['#all'] END
       FROM (SELECT public.b2_json(b) AS j OFFSET 0) x $$;

-- A queue item of the core's own worker: kind Work, its text written by the worker. The kind alone is not enough: what anybody else wrote is not.
CREATE FUNCTION core_worker_item(b text, writer uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN writer = (SELECT w.id FROM public.core_worker_id w LIMIT 1) THEN coalesce(public.b2_json(b) ->> 'kind' = 'Work', false) ELSE false END
$$;

-- The terms the index keeps for a record: every term of its body, but for a queue item of the core's own worker only the derived ones. One is
-- made for each run of an automation and nobody looks for it by a word; it is found by its kind, its queue and its id as before. Items written
-- before step 130 may have their words still: the check, the list of faults and the repair pass over those.
CREATE FUNCTION core_kept_terms(b text, writer uuid) RETURNS text[] LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN public.core_worker_item(b, writer) THEN public.core_find_terms(b) ELSE public.core_index_terms(b) END
$$;

-- The keys of a node: every holder of a see or change link to it, and every collection it is in.
CREATE FUNCTION core_search_keys(n uuid) RETURNS uuid[] LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(SELECT a.src FROM public.link a WHERE a.dst = n AND a.kind BETWEEN 2 AND 3
               UNION SELECT c.anc FROM public.closure c WHERE c.node = n AND c.kind = 5)
$$;

-- ---- The writers
-- One writer per (key, node) pair at a time: each takes the pair's advisory lock before it reads what is committed. The pairs of a record made
-- in the same transaction need none: nobody else can see it yet.
-- True while a worker is draining the queue.
CREATE FUNCTION core_search_queues() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.search_drain_at d WHERE d.at > now() - interval '30 seconds')
$$;

-- A body changes: the terms it lost go at once under every key; the gained ones are queued, one pair a key. A new node needs nothing here:
-- its creator's change link indexes it. The two differences are computed once an edit, so an unchanged term costs neither an index probe
-- a key nor a scan of the other list.
CREATE FUNCTION search_body() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE w uuid := (SELECT i.id FROM public.core_worker_id i LIMIT 1); o text[]; n text[]; ks uuid[]; removed text[]; added text[];
BEGIN
  IF OLD.body = NEW.body AND (OLD."by" = w OR NEW."by" = w) IS NOT TRUE THEN RETURN NULL; END IF;
  o := public.core_index_terms(OLD.body); n := public.core_kept_terms(NEW.body, NEW."by"); ks := public.core_search_keys(NEW.id);
  removed := ARRAY(SELECT unnest(o) EXCEPT SELECT unnest(n));   -- of every term it had: an item written before words were left out has them still
  IF cardinality(removed) > 0 THEN
    DELETE FROM public.search_idx WHERE node = NEW.id AND key = ANY (ks) AND term = ANY (removed);
  END IF;
  IF OLD."by" = w THEN o := public.core_kept_terms(OLD.body, w); END IF;
  added := ARRAY(SELECT unnest(n) EXCEPT SELECT unnest(o));
  IF cardinality(added) = 0 THEN RETURN NULL; END IF;
  IF public.core_search_queues() THEN
    INSERT INTO public.search_pending (key, node) SELECT k, NEW.id FROM unnest(ks) k ON CONFLICT DO NOTHING;
  ELSE
    INSERT INTO public.search_idx (key, term, seq, node) SELECT k, t, NEW.seq, NEW.id FROM unnest(ks) k, unnest(added) t
      ON CONFLICT DO NOTHING;
  END IF;
  RETURN NULL;
END$$;
-- Another writer of the same text counts too: whose text it is decides what is kept (core_kept_terms).
CREATE TRIGGER node_search AFTER UPDATE ON node FOR EACH ROW WHEN (OLD.body IS DISTINCT FROM NEW.body OR OLD.by IS DISTINCT FROM NEW.by) EXECUTE FUNCTION search_body();

-- A grant is added: its pair is queued. A grant is removed: its entries and its queued pair go, unless another link still keys the pair.
CREATE FUNCTION search_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text; q bigint; m uuid; s uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.src ELSE OLD.src END; d uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.dst ELSE OLD.dst END;
        first xid8 := (SELECT f.tx FROM public.fact f WHERE f.node = d ORDER BY f.id LIMIT 1);   -- the write that made it (core_made_here)
BEGIN
  -- a node with nothing recorded by another transaction is being made by this one (its maker's grant comes before its `node.create`)
  IF TG_OP = 'DELETE' OR first <> pg_current_xact_id() THEN
    PERFORM pg_advisory_xact_lock(20261122, (hashtext(s::text || ':' || d::text) & 255));   -- 256 of them: the lock table stays small
  END IF;
  IF TG_OP = 'INSERT' THEN
    -- '#all' there means every term is there, or the pair is queued already (the drain, the fill and the repair add '#all'
    -- only with every term of the body they read, in one statement; search_body queues every key of a node whose body gained terms)
    IF EXISTS (SELECT 1 FROM public.search_idx x WHERE x.key = s AND x.term = '#all' AND x.node = d) THEN RETURN NULL; END IF;
    IF public.core_search_queues() THEN
      INSERT INTO public.search_pending (key, node) VALUES (s, d) ON CONFLICT DO NOTHING;   -- core_search_drain adds the entries
    ELSE
      SELECT body, seq, by INTO b, q, m FROM public.node WHERE id = d FOR SHARE;
      INSERT INTO public.search_idx (key, term, seq, node) SELECT s, t, q, d FROM unnest(public.core_kept_terms(b, m)) t
        ON CONFLICT (key, term, node) DO NOTHING;
    END IF;
  ELSE
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = s AND a.dst = d AND a.kind BETWEEN 2 AND 3)
       OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = d AND c.kind = 5 AND c.anc = s) THEN RETURN NULL; END IF;
    PERFORM 1 FROM public.node WHERE id = d FOR SHARE;
    DELETE FROM public.search_idx WHERE node = d AND key = s;   -- by (key, node), not one term at a time
    DELETE FROM public.search_pending WHERE key = s AND node = d;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER link_search_i AFTER INSERT ON link FOR EACH ROW WHEN (NEW.kind IN (2, 3)) EXECUTE FUNCTION search_grant();
CREATE TRIGGER link_search_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind IN (2, 3)) EXECUTE FUNCTION search_grant();

-- A node is filed: closure gains (node, collection) pairs, and each is queued. One statement-level trigger per direction.
-- The rows are taken by node and joined with nothing: the plan of a connection's first filing, of one record, stays for a later one of ten thousand.
CREATE FUNCTION search_in_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || m.node::text) & 255) AS b
             FROM (SELECT a.node, array_agg(a.anc) AS ancs FROM added a WHERE a.kind = 5 GROUP BY a.node OFFSET 0) m, unnest(m.ancs) anc
            WHERE NOT public.core_made_here(m.node) ORDER BY 1) x;
  IF public.core_search_queues() THEN
    INSERT INTO public.search_pending (key, node) SELECT DISTINCT anc, node FROM added WHERE kind = 5 ON CONFLICT DO NOTHING;
    RETURN NULL;
  END IF;
  WITH d AS MATERIALIZED (SELECT node, array_agg(DISTINCT anc) AS ancs FROM added WHERE kind = 5 GROUP BY node),
       n AS MATERIALIZED (SELECT d.node, d.ancs, b.seq, public.core_kept_terms(b.body, b.by) AS ts
                            FROM d, LATERAL (SELECT body, seq, by FROM public.node WHERE id = d.node FOR SHARE) b)
  INSERT INTO public.search_idx (key, term, seq, node)
    SELECT x.anc, t, n.seq, n.node FROM n, unnest(n.ancs) AS x(anc), unnest(n.ts) t
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER closure_search_i AFTER INSERT ON closure REFERENCING NEW TABLE AS added FOR EACH STATEMENT EXECUTE FUNCTION search_in_add();

CREATE FUNCTION search_in_drop() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM dropped WHERE kind = 5 ORDER BY 1) x;
  PERFORM 1 FROM public.node n WHERE n.id IN (SELECT node FROM dropped WHERE kind = 5) ORDER BY n.id FOR SHARE;
  DELETE FROM public.search_idx s USING (
      SELECT DISTINCT x.anc, x.node FROM dropped x
      WHERE x.kind = 5
        AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
        AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3)) d
    WHERE s.node = d.node AND s.key = d.anc;   -- by (key, node), not one term at a time
  DELETE FROM public.search_pending p USING (SELECT DISTINCT node, anc FROM dropped WHERE kind = 5) x
   WHERE p.key = x.anc AND p.node = x.node
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
     AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3);
  RETURN NULL;
END$$;
CREATE TRIGGER closure_search_d AFTER DELETE ON closure REFERENCING OLD TABLE AS dropped FOR EACH STATEMENT EXECUTE FUNCTION search_in_drop();

-- Takes the oldest `lim` queued pairs and writes their entries. For each pair whose lock is free (tried, never waited on) and whose node is
-- not being edited: the queued entry is deleted, and when the key still keys the node, the terms are written. A pair whose node is gone is
-- dropped. It stops after the pair that passes `ms` milliseconds; one drain runs at a time.
-- Answers the nodes whose pairs it took (the caller wakes their readers), how many pairs are still queued (read up to 10,000) and the age in
-- seconds of the oldest (NULL: none). A negative `ms` drains the queue alone, for -ms milliseconds. What is left of the milliseconds goes to the heads of older records, when that fill is switched on (heads.sql), and to
-- the fields a kind is sorted by (core_order_fill_more, in index-fields.sql), to the consents that hold now (access/consent.sql), to the rows
-- of names (records/keys.sql), to the earlier texts (records/history.sql) and to the state of records (records/life.sql). The API's change
-- listener calls it every tick (core/api/listen.py).
CREATE FUNCTION core_search_drain(lim int, ms int) RETURNS TABLE (nodes uuid[], queued bigint, oldest_s numeric) LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); q numeric := abs(coalesce(ms, 0)); tm boolean := current_setting('core.timing', true) = 'on'; t1 timestamptz;
        mt numeric := 0; mi numeric := 0; pk uuid[]; pn uuid[]; r record; k uuid; ts text[]; got uuid[] := '{}';
BEGIN
  IF coalesce(lim, 0) >= 1 AND pg_try_advisory_xact_lock(20261205, 98) THEN
    IF NOT EXISTS (SELECT 1 FROM public.search_drain_at d WHERE d.at > now() - interval '5 seconds') THEN
      INSERT INTO public.search_drain_at (one, at) VALUES (true, now()) ON CONFLICT (one) DO UPDATE SET at = excluded.at;
    END IF;
    SELECT array_agg(q.key), array_agg(q.node) INTO pk, pn
      FROM (SELECT p.key, p.node FROM public.search_pending p ORDER BY p.at LIMIT lim) q
     WHERE pg_try_advisory_xact_lock(20261122, (hashtext(q.key::text || ':' || q.node::text) & 255));
    IF pk IS NOT NULL THEN
      <<nodes>>
      FOR r IN SELECT n.id, n.seq, n.body, n.by FROM public.node n WHERE n.id = ANY (pn) ORDER BY n.id FOR SHARE SKIP LOCKED LOOP
        t1 := clock_timestamp(); ts := public.core_kept_terms(r.body, r."by"); mt := mt + extract(epoch FROM clock_timestamp() - t1) * 1000;
        FOR k IN SELECT u.k FROM unnest(pk, pn) u(k, n) WHERE u.n = r.id LOOP
          t1 := clock_timestamp();
          DELETE FROM public.search_pending p WHERE p.key = k AND p.node = r.id;
          IF FOUND THEN
            got := got || r.id;
            IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = k AND a.dst = r.id AND a.kind BETWEEN 2 AND 3)
               OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.id AND c.kind = 5 AND c.anc = k) THEN
              INSERT INTO public.search_idx (key, term, seq, node) SELECT k, t, r.seq, r.id FROM unnest(ts) t
                ON CONFLICT (key, term, node) DO NOTHING;
            END IF;
          END IF;
          mi := mi + extract(epoch FROM clock_timestamp() - t1) * 1000;
          EXIT nodes WHEN clock_timestamp() - t0 > q * interval '1 millisecond';
        END LOOP;
      END LOOP;
      IF clock_timestamp() - t0 <= q * interval '1 millisecond' THEN
        DELETE FROM public.search_pending p USING unnest(pk, pn) u(k, n)
         WHERE p.key = u.k AND p.node = u.n AND NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = u.n);
      END IF;
    END IF;
    IF pk IS NOT NULL THEN PERFORM public.core_statistics(); END IF;
    -- the fills ask once here, in this one transaction: beside an erase at work the call answers false after 200 ms and they all rest
    IF coalesce(ms, 0) >= 0 AND public.core_fill_may(held => false) THEN   -- a negative ms drains the queue alone: the fills rest
    PERFORM public.core_head_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_order_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_consent_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    IF NOT public.core_rights_filled() THEN PERFORM public.core_rights_fill_more(5000); END IF;
    PERFORM public.core_rights_check_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_names_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_node_rev_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_now_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_life_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    IF NOT public.core_link_log_filled() THEN PERFORM public.core_link_log_fill_more(5000); END IF;
    END IF;
    IF tm THEN
      PERFORM public.core_timing_add('core_search_drain.terms', mt);
      PERFORM public.core_timing_add('core_search_drain.insert', mi);
    END IF;
  END IF;
  RETURN QUERY SELECT ARRAY(SELECT DISTINCT u FROM unnest(got) u),
                      (SELECT count(*) FROM (SELECT 1 FROM public.search_pending LIMIT 10000) c),
                      (SELECT round(extract(epoch FROM now() - p.at)::numeric, 1) FROM public.search_pending p ORDER BY p.at LIMIT 1);
END$$;

-- The fill, for a database whose index is older than this code: the next `lim` nodes by id, each under every key it has, get what the writers
-- above would give them: the seq on every entry, and every term that is missing. It takes the writers' locks in their order and reads the
-- keys again under them, so a grant or a filing that goes meanwhile leaves no entry behind. One fill at a time.
-- Returns the entries it changed, 0 when another fill holds the lock, NULL once done. The API's change listener runs it.
CREATE FUNCTION core_search_fill(lim int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE pos uuid; ns uuid[]; a bigint; b bigint;
BEGIN
  IF NOT public.core_fill_may(held => false) THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  IF coalesce(lim, 0) < 1 THEN RETURN 0; END IF;
  IF EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN RETURN NULL; END IF;
  IF NOT pg_try_advisory_xact_lock(20261205, 36) THEN RETURN 0; END IF;
  SELECT f.upto INTO pos FROM public.core_search_fill f;
  ns := ARRAY(SELECT n.id FROM public.node n WHERE pos IS NULL OR n.id > pos ORDER BY n.id LIMIT lim);
  -- the fill yields to writers: each pair lock and each node lock only if free (a writer has one: answer 0 now, the leader
  -- calls again later), so a writer never queues behind a batch, and a batch never waits with locks a writer needs
  IF EXISTS (SELECT 1 FROM (SELECT DISTINCT (hashtext(k::text || ':' || y.id::text) & 255) AS b FROM unnest(ns) y(id),
                                   unnest(public.core_search_keys(y.id)) k ORDER BY 1) x
              WHERE NOT pg_try_advisory_xact_lock(20261122, x.b)) THEN RETURN 0; END IF;
  BEGIN
    PERFORM 1 FROM public.node n WHERE n.id = ANY (ns) ORDER BY n.id FOR SHARE NOWAIT;
  EXCEPTION WHEN lock_not_available THEN RETURN 0;
  END;
  DROP TABLE IF EXISTS pg_temp.core_search_fp;
  CREATE TEMP TABLE core_search_fp ON COMMIT DROP AS
    SELECT k AS key, n.id AS node, n.seq, n.body, n.by FROM public.node n, unnest(public.core_search_keys(n.id)) k WHERE n.id = ANY (ns);
  WITH u AS (UPDATE public.search_idx s SET seq = p.seq FROM pg_temp.core_search_fp p, unnest(public.core_terms(p.body)) t(term)
              WHERE s.key = p.key AND s.term = t.term AND s.node = p.node AND s.seq IS NULL RETURNING 1)
  SELECT count(*) INTO a FROM u;
  WITH i AS (INSERT INTO public.search_idx (key, term, seq, node) SELECT p.key, t, p.seq, p.node FROM pg_temp.core_search_fp p,
                                                                          unnest(public.core_kept_terms(p.body, p.by)) t
             ON CONFLICT DO NOTHING RETURNING 1)
  SELECT count(*) INTO b FROM i;
  DROP TABLE pg_temp.core_search_fp;
  DELETE FROM public.core_search_fill;
  IF coalesce(cardinality(ns), 0) < lim THEN
    INSERT INTO public.core_search_fill (upto, done) VALUES (NULL, true);
    RETURN NULL;
  END IF;
  INSERT INTO public.core_search_fill (upto, done) VALUES (ns[cardinality(ns)], false);
  RETURN a + b;
END$$;

-- ---- Reading beside the index
-- While the fill runs, find reads each key's candidates from what the index is made from, so the answer is the filled index's own: a leading
-- word from that word's entries with the node's seq, a leading derived term from the key's nodes; every further term by its entry or from the
-- body. Slower than the index, never different.
CREATE FUNCTION core_find_gap(k uuid, t1 text, more text[]) RETURNS TABLE (seq bigint, node uuid) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.seq, n.id FROM public.node n
   WHERE n.id IN (SELECT s.node FROM public.search_idx s WHERE left(t1, 1) <> '#' AND s.key = k AND s.term = t1
                  UNION ALL SELECT a.dst FROM public.link a WHERE left(t1, 1) = '#' AND a.src = k AND a.kind BETWEEN 2 AND 3
                  UNION ALL SELECT c.node FROM public.closure c WHERE left(t1, 1) = '#' AND c.anc = k AND c.kind = 5)
     AND (left(t1, 1) <> '#' OR t1 = ANY (public.core_find_terms(n.body)))
     AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT CASE WHEN left(w.t, 1) = '#' THEN w.t = ANY (public.core_find_terms(n.body))
                       ELSE EXISTS (SELECT 1 FROM public.search_idx s2 WHERE s2.key = k AND s2.term = w.t AND s2.node = n.id) END)
$$;

-- Whether x has the derived term '#kind:<k>', by the kind kept beside its body. Only for a k that a JSON value other than a string can
-- also read as (a number, true, a list) is the body opened to see that its kind is a string.
CREATE FUNCTION core_kind_is(x uuid, k text) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN length(k) NOT BETWEEN 1 AND 94 OR public.core_kind_of(x) IS DISTINCT FROM k THEN false
              WHEN k ~ '^[-0-9{[]' OR k IN ('true', 'false') THEN
                coalesce((SELECT jsonb_typeof(public.b2_json(n.body) -> 'kind') = 'string' FROM public.node n WHERE n.id = x), false)
              ELSE true END
$$;

-- The queued candidates of a find: the nodes queued under the keys ks that have t1 and every term of more, by the terms the drain will
-- write. The CASE keeps the order: the kind first, which opens no body, then the words, each looked for in the lower-cased body as a whole
-- word (what core_terms splits it into), so that a long body is never split. A word is letters, digits and _ only, so it is its own pattern.
-- The kind is read from the heads joined once, not asked record by record; a record without a head, and a kind that another JSON value can
-- also read as, are asked of core_kind_is. It is inlined into find (one SELECT, not SECURITY DEFINER), so it has no SET search_path, which
-- would keep it from that: every name in it is written with its schema, and what calls it sets the path.
CREATE FUNCTION core_find_queued(ks uuid[], t1 text, more text[]) RETURNS TABLE (seq bigint, node uuid) LANGUAGE sql STABLE AS $$
  SELECT n.seq, n.id FROM public.node n LEFT JOIN public.node_head h ON h.node = n.id
   WHERE n.id IN (SELECT p.node FROM public.search_pending p WHERE p.key = ANY (ks))
     AND CASE WHEN EXISTS (SELECT 1 FROM unnest(ARRAY[t1] || more) w(t) WHERE left(w.t, 6) = '#kind:' AND NOT
                                CASE WHEN h.node IS NULL OR length(w.t) NOT BETWEEN 7 AND 100 OR substr(w.t, 7) ~ '^[-0-9{[]' OR substr(w.t, 7) IN ('true', 'false')
                                     THEN public.core_kind_is(n.id, substr(w.t, 7)) ELSE h.kind IS NOT DISTINCT FROM substr(w.t, 7) END) THEN false
              WHEN NOT EXISTS (SELECT 1 FROM unnest(ARRAY[t1] || more) w(t) WHERE left(w.t, 1) <> '#') THEN true
              WHEN public.core_worker_item(n.body, n.by) THEN false   -- its words are not kept
              ELSE (SELECT bool_and(CASE WHEN strpos(y.b, w.t) = 0 THEN false ELSE y.b ~ ('(^|[^[:alnum:]_])' || w.t || '($|[^[:alnum:]_])') END)
                      FROM (SELECT lower(n.body) AS b OFFSET 0) y, unnest(ARRAY[t1] || more) w(t) WHERE left(w.t, 1) <> '#') END
$$;

-- ---- Upkeep
-- The rebuild reads closure as it stands: check closure first (records/nesting.sql). A queued pair's missing entries are on their way, so
-- they are not counted as missing. The repair holds SHARE on search_idx: writers wait for it, readers do not.
CREATE FUNCTION core_search_rebuilt() RETURNS TABLE (key uuid, term text, seq bigint, node uuid) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT k.key, t.term, n.seq, k.node FROM (
      SELECT a.src AS key, a.dst AS node FROM public.link a WHERE a.kind BETWEEN 2 AND 3
      UNION SELECT c.anc, c.node FROM public.closure c WHERE c.kind = 5) k, public.node n, unnest(public.core_kept_terms(n.body, n.by)) t(term)
   WHERE n.id = k.node
$$;

CREATE FUNCTION core_search_diff() RETURNS TABLE (key uuid, term text, seq bigint, node uuid, what text) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET enable_hashjoin = off SET enable_mergejoin = off AS $$
#variable_conflict use_column
DECLARE r record; last uuid; ts text[];
BEGIN
  FOR r IN SELECT i.key AS k, i.term AS t, i.seq AS q, i.node AS d, n.seq AS nq, n.body AS b
             FROM public.search_idx i LEFT JOIN public.node n ON n.id = i.node LOOP
    IF r.d IS DISTINCT FROM last THEN last := r.d; ts := CASE WHEN r.nq IS NULL THEN NULL ELSE public.core_index_terms(r.b) END; END IF;
    IF r.nq IS NULL OR r.q IS DISTINCT FROM r.nq OR NOT (r.t = ANY (ts))
       OR NOT (EXISTS (SELECT 1 FROM public.link a WHERE a.src = r.k AND a.dst = r.d AND a.kind BETWEEN 2 AND 3)
               OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.d AND c.kind = 5 AND c.anc = r.k)) THEN
      key := r.k; term := r.t; seq := r.q; node := r.d; what := 'extra'; RETURN NEXT;
    END IF;
  END LOOP;
  RETURN QUERY
  SELECT k.key, t.term, n.seq, k.node, 'missing'::text FROM (
      SELECT a.src AS key, a.dst AS node FROM public.link a WHERE a.kind = 2
      UNION ALL SELECT a.src, a.dst FROM public.link a WHERE a.kind = 3
        AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = a.src AND b.dst = a.dst AND b.kind = 2)
      UNION ALL SELECT c.anc, c.node FROM public.closure c WHERE c.kind = 5
        AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = c.anc AND b.dst = c.node AND b.kind BETWEEN 2 AND 3)) k
    JOIN public.node n ON n.id = k.node, unnest(ARRAY(SELECT DISTINCT u FROM unnest(public.core_kept_terms(n.body, n.by)) u)) t(term)
   WHERE NOT EXISTS (SELECT 1 FROM public.search_idx s WHERE s.key = k.key AND s.term = t.term AND s.node = k.node AND s.seq = n.seq
                     OFFSET 0)
     AND NOT EXISTS (SELECT 1 FROM public.search_pending p WHERE p.key = k.key AND p.node = k.node);   -- queued, not missing
END$$;

-- The count of core_search_diff without listing it: the entries that are not of the text as it is, and the kept ones that are missing.
CREATE FUNCTION core_search_check() RETURNS bigint LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp SET enable_hashjoin = off SET enable_mergejoin = off AS $$
  SELECT (SELECT count(*) FROM public.search_idx) - count(*) FILTER (WHERE x.present)
         + count(*) FILTER (WHERE NOT x.present AND NOT x.queued AND x.kept)
    FROM (SELECT EXISTS (SELECT 1 FROM public.search_idx s WHERE s.key = k.key AND s.term = t.term AND s.node = k.node AND s.seq = n.seq) AS present,
                 k.queued, NOT public.core_worker_item(n.body, n.by) OR t.term = ANY (public.core_find_terms(n.body)) AS kept
            FROM (SELECT k0.key, k0.node, EXISTS (SELECT 1 FROM public.search_pending p WHERE p.key = k0.key AND p.node = k0.node) AS queued
                    FROM (SELECT a.src AS key, a.dst AS node FROM public.link a WHERE a.kind = 2
                          UNION ALL SELECT a.src, a.dst FROM public.link a WHERE a.kind = 3
                            AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = a.src AND b.dst = a.dst AND b.kind = 2)
                          UNION ALL SELECT c.anc, c.node FROM public.closure c WHERE c.kind = 5
                            AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = c.anc AND b.dst = c.node AND b.kind BETWEEN 2 AND 3)) k0) k
            JOIN public.node n ON n.id = k.node, unnest(ARRAY(SELECT DISTINCT u FROM unnest(public.core_index_terms(n.body)) u)) t(term)) x
$$;

CREATE FUNCTION core_search_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  LOCK TABLE public.search_idx IN SHARE MODE;
  DROP TABLE IF EXISTS pg_temp.core_search_rb;
  CREATE TEMP TABLE core_search_rb ON COMMIT DROP AS SELECT * FROM public.core_search_rebuilt();
  WITH old AS MATERIALIZED (SELECT r.key, t.term, r.seq, r.node FROM pg_temp.core_search_rb r JOIN public.node n ON n.id = r.node, unnest(public.core_index_terms(n.body)) t(term)
                             WHERE r.term = '#all' AND public.core_worker_item(n.body, n.by)),   -- the words an item may have still: no fault
  x AS (DELETE FROM public.search_idx s WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_search_rb r
                                                      WHERE r.key = s.key AND r.term = s.term AND r.seq = s.seq AND r.node = s.node)
                                          AND NOT EXISTS (SELECT 1 FROM old o WHERE o.key = s.key AND o.term = s.term AND o.seq = s.seq AND o.node = s.node) RETURNING 1)
  SELECT count(*) INTO a FROM x;
  WITH y AS (INSERT INTO public.search_idx (key, term, seq, node) SELECT r.key, r.term, r.seq, r.node FROM pg_temp.core_search_rb r
             ON CONFLICT DO NOTHING RETURNING 1)
  SELECT count(*) INTO b FROM y;
  DELETE FROM public.core_search_fill;
  INSERT INTO public.core_search_fill (upto, done) VALUES (NULL, true);
  ANALYZE public.search_idx;
  RETURN a + b;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_search_drain(int, int), core_search_fill(int) TO core_app;
