-- core/sql/88-search-queue.sql . step 98 (search-index writes queued to the worker, 17 Dec 2026), **NO DATA**: speed only. Catalog
-- only: two tables (empty), three functions added, six re-bodied here and two in 55-end.sql (core_find, core_find_sorted), in place
-- (same signatures, settings, grants); no trigger, column of another table or stored record touched. Measured (step 91/97 timing):
-- link_search_i ~600 ms per grant link of a big body (one search_idx entry per distinct word, three btrees), and core_node_key
-- ~1.1 s (its owner `change` link runs the same trigger).
--
-- 1. What moves. While a drain is live (search_drain_at, below), every writer that ADDS entries only queues the pair (key, node) in
--    search_pending: a grant (link kind 2 or 3, search_grant; a new node is indexed by its creator's `change` link, node_owner), an
--    `in` (closure kind 5, search_in_add), and a body edit that gains terms (search_body, one pair per key of the node). The brain's
--    worker (brain-api's change listener, the leader, core/api/listen.py) drains the queue with core_search_drain: the same entries
--    (key, term, seq, node) these functions wrote. With no live drain (code before step 98 leads: a roll, a roll back) the writers
--    write the entries themselves, as at step 97.
-- 2. Findable at commit: the queue counts as the index. core_find and core_find_sorted (55-end.sql) take as candidates,
--    beside the index's entries, the queued pairs under the caller's keys whose node's body has every term (core_find_queued), the
--    answer an index with those entries written at once gives. The drain only lowers the cost.
-- 3. What stays synchronous: every REMOVAL. A grant that goes and an `in` that goes delete their entries in the writing transaction,
--    as before, AND the pair's queued entry, under the same per-pair lock; a body edit deletes the terms it lost at once; erase deletes
--    links and closure through these same functions, and the drain drops a pair whose node is gone. So nothing is findable after its
--    grant goes, and a word taken out of a body stops matching at once.
-- 4. The index stays a candidate list, not an authority: core_find filters every candidate with core_access (55-end.sql), so a
--    queued or stale entry does not show a record to a caller that may not see it.
-- 5. Locks: a grant and an `in` still take the writers' per-pair advisory lock (20261122) before they queue, so a removal of the same
--    pair waits for them (or they for it) and reads the other's committed link; the drain only tries those locks and the nodes'
--    FOR SHARE (SKIP LOCKED): it does not wait on a writer, and a writer waits on it at most one call (its ms).
SET ROLE core_owner;

-- the queue: one entry per (key, node) pair whose entries a writer added while a drain was live; at, when it was first queued (the
-- drain reads the oldest first). Owner only, like search_idx: the writers, the drain and find are SECURITY DEFINER.
CREATE TABLE search_pending (
  key  uuid NOT NULL,
  node uuid NOT NULL,
  at   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (key, node)
);
CREATE INDEX search_pending_at ON search_pending (at);
ALTER TABLE search_pending ENABLE ROW LEVEL SECURITY; ALTER TABLE search_pending FORCE ROW LEVEL SECURITY;
-- when a drain last ran (one entry, written by core_search_drain at most once every 5 s): the writers queue only while it is under
-- 30 s old, so code that does not drain (before step 98) leaves no queue behind it. Owner only.
CREATE TABLE search_drain_at (
  one boolean PRIMARY KEY DEFAULT true CHECK (one),
  at  timestamptz NOT NULL
);
ALTER TABLE search_drain_at ENABLE ROW LEVEL SECURITY; ALTER TABLE search_drain_at FORCE ROW LEVEL SECURITY;
CREATE FUNCTION core_search_queues() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.search_drain_at d WHERE d.at > now() - interval '30 seconds')
$$;
REVOKE ALL ON FUNCTION core_search_queues() FROM PUBLIC;

-- the queued candidates of a find: the nodes of the pairs queued under the keys ks whose body has t1 and every term of more, by the
-- same terms the drain will write (core_index_terms). A word is looked for in the lower-cased body first (strpos: every word core_terms
-- gives is a substring of it), so a body without it is not split. Inlined into find (one SELECT, no SET, not SECURITY DEFINER).
-- Cost: one probe of search_pending's key per key when nothing is queued under them; else one body read per queued pair under them.
CREATE FUNCTION core_find_queued(ks uuid[], t1 text, more text[]) RETURNS TABLE (seq bigint, node uuid) LANGUAGE sql STABLE AS $$
  SELECT n.seq, n.id FROM public.node n
   WHERE n.id IN (SELECT p.node FROM public.search_pending p WHERE p.key = ANY (ks))
     AND (left(t1, 1) = '#' OR strpos(lower(n.body), t1) > 0)
     AND (ARRAY[t1] || more) <@ public.core_index_terms(n.body)
$$;
REVOKE ALL ON FUNCTION core_find_queued(uuid[], text, text[]) FROM PUBLIC;

-- body edit: the lost terms go at once under every key; the gained ones are queued, one pair per key (no live drain: written, as 47)
CREATE OR REPLACE FUNCTION search_body() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE o text[] := public.core_index_terms(OLD.body); n text[] := public.core_index_terms(NEW.body); ks uuid[] := public.core_search_keys(NEW.id);
BEGIN
  DELETE FROM public.search_idx WHERE key = ANY (ks) AND term = ANY (o) AND NOT (term = ANY (n)) AND node = NEW.id;
  IF NOT EXISTS (SELECT 1 FROM unnest(n) t WHERE NOT (t = ANY (o))) THEN RETURN NULL; END IF;
  IF public.core_search_queues() THEN   -- step 98: queued, drained by core_search_drain
    INSERT INTO public.search_pending (key, node) SELECT k, NEW.id FROM unnest(ks) k ON CONFLICT DO NOTHING;
  ELSE
    INSERT INTO public.search_idx (key, term, seq, node) SELECT k, t, NEW.seq, NEW.id FROM unnest(ks) k, unnest(n) t WHERE NOT (t = ANY (o))
      ON CONFLICT DO NOTHING;
  END IF;
  RETURN NULL;
END$$;

-- grant added: queued under the pair lock (no live drain: written, as step 93); grant removed: as step 93 had it, and the pair's
-- queued entry goes too
CREATE OR REPLACE FUNCTION search_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text; q bigint; s uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.src ELSE OLD.src END; d uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.dst ELSE OLD.dst END;
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, (hashtext(s::text || ':' || d::text) & 255));   -- 256 buckets: bounded locks (25)
  IF TG_OP = 'INSERT' THEN
    -- step 93: '#all' there means every term is there, or the pair is queued already (the drain, the fill and the repair add '#all'
    -- only with every term of the body they read, in one statement; search_body queues every key of a node whose body gained terms)
    IF EXISTS (SELECT 1 FROM public.search_idx x WHERE x.key = s AND x.term = '#all' AND x.node = d) THEN RETURN NULL; END IF;
    IF public.core_search_queues() THEN
      INSERT INTO public.search_pending (key, node) VALUES (s, d) ON CONFLICT DO NOTHING;   -- step 98: core_search_drain adds the entries
    ELSE
      SELECT body, seq INTO b, q FROM public.node WHERE id = d FOR SHARE;
      INSERT INTO public.search_idx (key, term, seq, node) SELECT s, t, q, d FROM unnest(public.core_index_terms(b)) t
        ON CONFLICT (key, term, node) DO NOTHING;
    END IF;
  ELSE
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = s AND a.dst = d AND a.kind BETWEEN 2 AND 3)
       OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = d AND c.kind = 5 AND c.anc = s) THEN RETURN NULL; END IF;
    SELECT body INTO b FROM public.node WHERE id = d FOR SHARE;
    DELETE FROM public.search_idx WHERE key = s AND term = ANY (public.core_index_terms(b)) AND node = d;
    DELETE FROM public.search_pending WHERE key = s AND node = d;
  END IF;
  RETURN NULL;
END$$;

-- `in` added: the new (collection, node) pairs queued under their pair locks (no live drain: written, as step 90)
CREATE OR REPLACE FUNCTION search_in_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM added WHERE kind = 5 ORDER BY 1) x;
  IF public.core_search_queues() THEN
    INSERT INTO public.search_pending (key, node) SELECT DISTINCT anc, node FROM added WHERE kind = 5 ON CONFLICT DO NOTHING;
    RETURN NULL;
  END IF;
  WITH d AS MATERIALIZED (SELECT DISTINCT node FROM added WHERE kind = 5),
       n AS MATERIALIZED (SELECT d.node, b.seq, public.core_index_terms(b.body) AS ts
                            FROM d, LATERAL (SELECT body, seq FROM public.node WHERE id = d.node FOR SHARE) b)
  INSERT INTO public.search_idx (key, term, seq, node)
    SELECT x.anc, t, n.seq, x.node FROM (SELECT DISTINCT node, anc FROM added WHERE kind = 5) x JOIN n ON n.node = x.node, unnest(n.ts) t
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;

-- `in` removed: as before, and the queued entries of the pairs no longer keyed go too
CREATE OR REPLACE FUNCTION search_in_drop() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM dropped WHERE kind = 5 ORDER BY 1) x;
  PERFORM 1 FROM public.node n WHERE n.id IN (SELECT node FROM dropped WHERE kind = 5) ORDER BY n.id FOR SHARE;
  DELETE FROM public.search_idx s USING (
      SELECT x.anc, x.node, public.core_index_terms(n.body) AS ts FROM (SELECT DISTINCT node, anc FROM dropped WHERE kind = 5) x, public.node n
      WHERE n.id = x.node
        AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
        AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3)) d
    WHERE s.key = d.anc AND s.term = ANY (d.ts) AND s.node = d.node;
  DELETE FROM public.search_pending p USING (SELECT DISTINCT node, anc FROM dropped WHERE kind = 5) x
   WHERE p.key = x.anc AND p.node = x.node
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
     AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3);
  RETURN NULL;
END$$;

-- The drain: it first marks itself live (search_drain_at, written only when older than 5 s). Then the oldest `lim` queued pairs whose
-- pair lock is free (tried, not waited on), their nodes FOR SHARE SKIP LOCKED (a body edit in flight: next call), each node's terms
-- worked out once; per pair, under its lock: the queued entry deleted, and when it was still there and the key still keys the node (a
-- grant 2 or 3, or `in`), the entries search_grant writes (key, term, seq, node). A pair whose node is gone is dropped. Stops after
-- the pair that passes `ms` milliseconds; what is left waits for the next call. One drain at a time (tried). Answers the nodes whose
-- pairs it took off the queue (the caller wakes them), how many pairs are queued after it (read up to 10000) and the age in seconds
-- of the oldest (NULL: none). Timed (step 91) when core.timing is 'on': core_search_drain.terms, core_search_drain.insert.
-- Run by: brain-api's change listener, the leader, every tick (core/api/listen.py).
CREATE FUNCTION core_search_drain(lim int, ms int) RETURNS TABLE (nodes uuid[], queued bigint, oldest_s numeric) LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); tm boolean := current_setting('core.timing', true) = 'on'; t1 timestamptz;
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
      FOR r IN SELECT n.id, n.seq, n.body FROM public.node n WHERE n.id = ANY (pn) ORDER BY n.id FOR SHARE SKIP LOCKED LOOP
        t1 := clock_timestamp(); ts := public.core_index_terms(r.body); mt := mt + extract(epoch FROM clock_timestamp() - t1) * 1000;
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
          EXIT nodes WHEN clock_timestamp() - t0 > greatest(coalesce(ms, 0), 0) * interval '1 millisecond';
        END LOOP;
      END LOOP;
      IF clock_timestamp() - t0 <= greatest(coalesce(ms, 0), 0) * interval '1 millisecond' THEN
        DELETE FROM public.search_pending p USING unnest(pk, pn) u(k, n)
         WHERE p.key = u.k AND p.node = u.n AND NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = u.n);
      END IF;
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
REVOKE ALL ON FUNCTION core_search_drain(int, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_search_drain(int, int) TO core_app;

-- The upkeep: a queued pair's entries are not missing, they are on their way (the drain adds them). core_search_check and the
-- `missing` half of core_search_diff leave out the terms of queued pairs that are not in the index yet; every other entry, and
-- every extra one, is counted as before. Writer and drain each commit a pair's queued entry with its link, closure or entries, so
-- one snapshot reads both or neither.
CREATE OR REPLACE FUNCTION core_search_diff() RETURNS TABLE (key uuid, term text, seq bigint, node uuid, what text) LANGUAGE plpgsql STABLE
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
    JOIN public.node n ON n.id = k.node, unnest(ARRAY(SELECT DISTINCT u FROM unnest(public.core_index_terms(n.body)) u)) t(term)
   WHERE NOT EXISTS (SELECT 1 FROM public.search_idx s WHERE s.key = k.key AND s.term = t.term AND s.node = k.node AND s.seq = n.seq
                     OFFSET 0)
     AND NOT EXISTS (SELECT 1 FROM public.search_pending p WHERE p.key = k.key AND p.node = k.node);   -- step 98: queued, not missing
END$$;
-- the count of core_search_diff: |index| - |expected| + 2m (47-find.sql), with a queued pair's absent terms in neither
-- `expected` nor m (they are absent from the index too, so |index EXCEPT expected| is unchanged)
CREATE OR REPLACE FUNCTION core_search_check() RETURNS bigint LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp SET enable_hashjoin = off SET enable_mergejoin = off AS $$
  SELECT (SELECT count(*) FROM public.search_idx) - count(*) FILTER (WHERE x.present OR NOT x.queued)
         + 2 * count(*) FILTER (WHERE NOT x.present AND NOT x.queued)
    FROM (SELECT EXISTS (SELECT 1 FROM public.search_idx s WHERE s.key = k.key AND s.term = t.term AND s.node = k.node AND s.seq = n.seq) AS present,
                 k.queued
            FROM (SELECT k0.key, k0.node, EXISTS (SELECT 1 FROM public.search_pending p WHERE p.key = k0.key AND p.node = k0.node) AS queued
                    FROM (SELECT a.src AS key, a.dst AS node FROM public.link a WHERE a.kind = 2
                          UNION ALL SELECT a.src, a.dst FROM public.link a WHERE a.kind = 3
                            AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = a.src AND b.dst = a.dst AND b.kind = 2)
                          UNION ALL SELECT c.anc, c.node FROM public.closure c WHERE c.kind = 5
                            AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = c.anc AND b.dst = c.node AND b.kind BETWEEN 2 AND 3)) k0) k
            JOIN public.node n ON n.id = k.node, unnest(ARRAY(SELECT DISTINCT u FROM unnest(public.core_index_terms(n.body)) u)) t(term)) x
$$;
