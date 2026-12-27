-- What         a run's queue item no longer puts its words into the search index
-- Rows         none is written, changed or deleted by the step: two functions are new, ten are replaced, and one trigger on node. The words of
--              items already written stay in the index; the check, the list of faults and the repair pass over them
-- Access       nobody sees or changes anything they could not before. A search by a word no longer finds the core worker's queue items made
--              from now on, for those who may see them; by kind, by queue and by id they are found as before
-- Way back     a new step with the ten functions and the trigger of step 129. The words left out meanwhile are then missing: each item's keys go
--              into search_pending, and the drain writes them, some at a time
-- from_sql: cb65ad19a98784f1
-- Locks        node, first and in short tries: writers of records wait until the step ends, readers do not
-- compat_min: 56
-- locks_shared: node
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_worker_item(b text, writer uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN writer = (SELECT w.id FROM public.core_worker_id w LIMIT 1) THEN coalesce(public.b2_json(b) ->> 'kind' = 'Work', false) ELSE false END
$$;

CREATE OR REPLACE FUNCTION core_kept_terms(b text, writer uuid) RETURNS text[] LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN public.core_worker_item(b, writer) THEN public.core_find_terms(b) ELSE public.core_index_terms(b) END
$$;

CREATE OR REPLACE FUNCTION search_body() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION search_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION search_in_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM added WHERE kind = 5
             AND node IN (SELECT m.node FROM (SELECT DISTINCT a.node FROM added a WHERE a.kind = 5 OFFSET 0) m WHERE NOT public.core_made_here(m.node)) ORDER BY 1) x;
  IF public.core_search_queues() THEN
    INSERT INTO public.search_pending (key, node) SELECT DISTINCT anc, node FROM added WHERE kind = 5 ON CONFLICT DO NOTHING;
    RETURN NULL;
  END IF;
  WITH d AS MATERIALIZED (SELECT DISTINCT node FROM added WHERE kind = 5),
       n AS MATERIALIZED (SELECT d.node, b.seq, public.core_kept_terms(b.body, b.by) AS ts
                            FROM d, LATERAL (SELECT body, seq, by FROM public.node WHERE id = d.node FOR SHARE) b)
  INSERT INTO public.search_idx (key, term, seq, node)
    SELECT x.anc, t, n.seq, x.node FROM (SELECT DISTINCT node, anc FROM added WHERE kind = 5) x JOIN n ON n.node = x.node, unnest(n.ts) t
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_search_drain(lim int, ms int) RETURNS TABLE (nodes uuid[], queued bigint, oldest_s numeric) LANGUAGE plpgsql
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
          EXIT nodes WHEN clock_timestamp() - t0 > greatest(coalesce(ms, 0), 0) * interval '1 millisecond';
        END LOOP;
      END LOOP;
      IF clock_timestamp() - t0 <= greatest(coalesce(ms, 0), 0) * interval '1 millisecond' THEN
        DELETE FROM public.search_pending p USING unnest(pk, pn) u(k, n)
         WHERE p.key = u.k AND p.node = u.n AND NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = u.n);
      END IF;
    END IF;
    IF pk IS NOT NULL THEN PERFORM public.core_statistics(); END IF;
    PERFORM public.core_head_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_order_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    IF tm THEN
      PERFORM public.core_timing_add('core_search_drain.terms', mt);
      PERFORM public.core_timing_add('core_search_drain.insert', mi);
    END IF;
  END IF;
  RETURN QUERY SELECT ARRAY(SELECT DISTINCT u FROM unnest(got) u),
                      (SELECT count(*) FROM (SELECT 1 FROM public.search_pending LIMIT 10000) c),
                      (SELECT round(extract(epoch FROM now() - p.at)::numeric, 1) FROM public.search_pending p ORDER BY p.at LIMIT 1);
END$$;

CREATE OR REPLACE FUNCTION core_search_fill(lim int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE pos uuid; ns uuid[]; a bigint; b bigint;
BEGIN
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

CREATE OR REPLACE FUNCTION core_find_queued(ks uuid[], t1 text, more text[]) RETURNS TABLE (seq bigint, node uuid) LANGUAGE sql STABLE AS $$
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

CREATE OR REPLACE FUNCTION core_search_rebuilt() RETURNS TABLE (key uuid, term text, seq bigint, node uuid) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT k.key, t.term, n.seq, k.node FROM (
      SELECT a.src AS key, a.dst AS node FROM public.link a WHERE a.kind BETWEEN 2 AND 3
      UNION SELECT c.anc, c.node FROM public.closure c WHERE c.kind = 5) k, public.node n, unnest(public.core_kept_terms(n.body, n.by)) t(term)
   WHERE n.id = k.node
$$;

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
    JOIN public.node n ON n.id = k.node, unnest(ARRAY(SELECT DISTINCT u FROM unnest(public.core_kept_terms(n.body, n.by)) u)) t(term)
   WHERE NOT EXISTS (SELECT 1 FROM public.search_idx s WHERE s.key = k.key AND s.term = t.term AND s.node = k.node AND s.seq = n.seq
                     OFFSET 0)
     AND NOT EXISTS (SELECT 1 FROM public.search_pending p WHERE p.key = k.key AND p.node = k.node);   -- queued, not missing
END$$;

CREATE OR REPLACE FUNCTION core_search_check() RETURNS bigint LANGUAGE sql STABLE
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

CREATE OR REPLACE FUNCTION core_search_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE TRIGGER node_search AFTER UPDATE ON node FOR EACH ROW WHEN (OLD.body IS DISTINCT FROM NEW.body OR OLD.by IS DISTINCT FROM NEW.by) EXECUTE FUNCTION search_body();
