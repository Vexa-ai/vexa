-- deploy/migrations/36.sql · step 35 -> 36 (core/sql/47-find.sql, 48-predicate.sql): search_idx gains seq (nullable) and two derived terms per
-- (key, node) with nothing written here (expand): writers give every new entry its seq and terms; core_search_fill gives the old ones theirs
-- (brain-api's listener runs it); until it is done core_find reads the same candidates from the word entries, link and closure. core_find,
-- core_find_sorted, core_when, core_cmp, core_epoch, core_find_terms, core_index_terms, core_find_gap, core_search_fill added; the four writers,
-- the upkeep and core_search re-bodied (core_search keeps its signature, so code of step 19..35 runs on it). 47-find.sql's last statement (a new
-- brain's done mark) is left out: on an upgrade the fill writes it. Undo: core_search_repair as step 35 had it, after seq and the new objects go.
-- from_sql: 7df586633e9f139e
-- compat_min: 19
-- core/sql/47-find.sql · schema step 36: find (census § 2, line 2). The search index orders by seq (26-provenance R3: given at insert,
-- never set by a caller), not by id: most ids are key hashes (23-own-ids), so "newest by id" was hash order. Two derived terms per
-- (key, node): '#kind:<kind>' and '#all'. core_terms splits words on anything but letters, digits and _, so no word has '#' or ':'.
-- core_find reads one set from the index: a kind, words, a predicate.v1 condition, a scope, an order, a cursor. Sight stays
-- core_access (43); nothing here decides it.
SET ROLE core_owner;

-- the derived terms of a body: '#all', and '#kind:<kind>' when the body is a JSON object whose kind is a string of 1..94 characters
-- ('#kind:' and 94 make core_terms' 100, the longest term a btree key accepts here)
-- (one expression, no FROM: it is inlined, so find's reads while the fill runs (3c) make no function call per node)
CREATE FUNCTION core_find_terms(b text) RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE WHEN jsonb_typeof(public.b2_json(b) -> 'kind') = 'string' AND length(public.b2_json(b) ->> 'kind') BETWEEN 1 AND 94
              THEN ARRAY['#all', '#kind:' || (public.b2_json(b) ->> 'kind')] ELSE ARRAY['#all'] END
$$;
-- every term the index keeps for a body: its words, then the derived terms. Every writer below calls this and nothing else, so a
-- later step that indexes declared fields only replaces this one body. STABLE: that step reads each kind's declaration.
CREATE FUNCTION core_index_terms(b text) RETURNS text[] LANGUAGE sql STABLE PARALLEL SAFE AS
  $$ SELECT public.core_terms(b) || public.core_find_terms(b) $$;
REVOKE ALL ON FUNCTION core_find_terms(text), core_index_terms(text) FROM PUBLIC;

-- 0. The index gains seq in place, and nothing in this step writes an entry (expand, then fill). seq is nullable: an entry made before this
--    step has none until the fill (3b) gives it its node's seq; every entry written from this step on carries it. The key
--    (key, term, node) stays: a node's seq is unique (one sequence, 26), so it names the same entry, and every writer and the fill find
--    an entry by it whether it has its seq or not. search_idx_seq keeps the entries that have their seq: "the next entries of one term
--    under one key, by seq, either way" is one range; node rides along for index-only reads. core_search_fill is the fill's place: empty,
--    the fill has not begun; upto, the last node it filled (by id); done, every entry has its seq and every derived term is there.
--    A new brain has nothing to fill: this file's last statement writes done (an upgrade's step leaves that to the fill).
ALTER TABLE public.search_idx ADD COLUMN seq bigint;
CREATE UNIQUE INDEX search_idx_seq ON public.search_idx (key, term, seq) INCLUDE (node) WHERE seq IS NOT NULL;
CREATE TABLE core_search_fill (upto uuid, done boolean NOT NULL);

-- 1. The upkeep: what the index must carry, as one definition; the difference, the count and the repair compare (key, term, seq, node).
--    The return shapes gain seq, so the two are made again; core_search_check reads the new diff as is. An entry the fill has not
--    reached yet differs from its definition (no seq, no derived terms), and the check counts it: until the fill is done the check
--    says how much is left. The repair rebuilds every entry, so after it the fill is done.
DROP FUNCTION core_search_diff();
DROP FUNCTION core_search_rebuilt();
CREATE FUNCTION core_search_rebuilt() RETURNS TABLE (key uuid, term text, seq bigint, node uuid) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT k.key, t.term, n.seq, k.node FROM (
      SELECT a.src AS key, a.dst AS node FROM public.link a WHERE a.kind BETWEEN 2 AND 3
      UNION SELECT c.anc, c.node FROM public.closure c WHERE c.kind = 5) k, public.node n, unnest(public.core_index_terms(n.body)) t(term)
   WHERE n.id = k.node
$$;
CREATE OR REPLACE FUNCTION core_search_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  LOCK TABLE public.search_idx IN SHARE MODE;
  DROP TABLE IF EXISTS pg_temp.core_search_rb;
  CREATE TEMP TABLE core_search_rb ON COMMIT DROP AS SELECT * FROM public.core_search_rebuilt();
  WITH x AS (DELETE FROM public.search_idx s WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_search_rb r
                                                      WHERE r.key = s.key AND r.term = s.term AND r.seq = s.seq AND r.node = s.node) RETURNING 1)
  SELECT count(*) INTO a FROM x;
  WITH y AS (INSERT INTO public.search_idx (key, term, seq, node) SELECT r.key, r.term, r.seq, r.node FROM pg_temp.core_search_rb r
             ON CONFLICT DO NOTHING RETURNING 1)
  SELECT count(*) INTO b FROM y;
  DELETE FROM public.core_search_fill;
  INSERT INTO public.core_search_fill (upto, done) VALUES (NULL, true);
  ANALYZE public.search_idx;
  RETURN a + b;
END$$;
CREATE FUNCTION core_search_diff() RETURNS TABLE (key uuid, term text, seq bigint, node uuid, what text) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET enable_hashjoin = off SET enable_mergejoin = off AS $$
#variable_conflict use_column
-- bounded: nothing is materialized, hashed or sorted whole (a production-size index is GBs; no temp files). extra: one pass over the
-- index in its stored order (a node's entries lie together), each entry looked up: its node and seq, its key's grant or `in`, its
-- term in the body (the body's terms worked out once per run of one node); missing: one pass over the key-node pairs (each pair
-- once: a grant of kind 2, else of kind 3, else `in`), each expected entry looked up by the index's key. The same answer as
-- "index EXCEPT core_search_rebuilt()" and its reverse.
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
                     OFFSET 0);   -- one lookup per expected entry, as core_search_check (never one match over the whole index)
END$$;
-- core_search_check: the count of core_search_diff without listing it, in one pass over the key-node pairs and a count of the index.
-- Both sides are sets (the index is unique on key, term, node; each pair and each term is taken once), so with m expected entries
-- missing, |index EXCEPT expected| = |index| - (|expected| - m), and the diff counts |index| - |expected| + 2m. No temp files.
CREATE OR REPLACE FUNCTION core_search_check() RETURNS bigint LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp SET enable_hashjoin = off SET enable_mergejoin = off AS $$
  SELECT (SELECT count(*) FROM public.search_idx) - count(*) + 2 * count(*) FILTER (WHERE NOT EXISTS (SELECT 1 FROM public.search_idx s
           WHERE s.key = k.key AND s.term = t.term AND s.node = k.node AND s.seq = n.seq))
    FROM (SELECT a.src AS key, a.dst AS node FROM public.link a WHERE a.kind = 2
          UNION ALL SELECT a.src, a.dst FROM public.link a WHERE a.kind = 3
            AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = a.src AND b.dst = a.dst AND b.kind = 2)
          UNION ALL SELECT c.anc, c.node FROM public.closure c WHERE c.kind = 5
            AND NOT EXISTS (SELECT 1 FROM public.link b WHERE b.src = c.anc AND b.dst = c.node AND b.kind BETWEEN 2 AND 3)) k
    JOIN public.node n ON n.id = k.node, unnest(ARRAY(SELECT DISTINCT u FROM unnest(public.core_index_terms(n.body)) u)) t(term)
$$;

-- 3. The writers, each as it stands today: search_body as 12 wrote it, search_grant, search_in_add and search_in_drop as 25 wrote them
--    (the same per-pair locks, in the same order, before the same FOR SHARE reads). What differs: seq in each entry, core_index_terms
--    in place of core_terms, and the columns named in each INSERT. An entry is still named by (key, term, node), so a writer finds an
--    entry the fill has not reached; one it adds while that node's old entries wait for the fill carries its seq at once.
CREATE OR REPLACE FUNCTION search_body() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE o text[] := public.core_index_terms(OLD.body); n text[] := public.core_index_terms(NEW.body); ks uuid[] := public.core_search_keys(NEW.id);
BEGIN
  DELETE FROM public.search_idx WHERE key = ANY (ks) AND term = ANY (o) AND NOT (term = ANY (n)) AND node = NEW.id;
  INSERT INTO public.search_idx (key, term, seq, node) SELECT k, t, NEW.seq, NEW.id FROM unnest(ks) k, unnest(n) t WHERE NOT (t = ANY (o))
    ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE OR REPLACE FUNCTION search_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text; q bigint; s uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.src ELSE OLD.src END; d uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.dst ELSE OLD.dst END;
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, (hashtext(s::text || ':' || d::text) & 255));   -- 256 buckets: bounded locks (25)
  IF TG_OP = 'INSERT' THEN
    SELECT body, seq INTO b, q FROM public.node WHERE id = d FOR SHARE;
    INSERT INTO public.search_idx (key, term, seq, node) SELECT s, t, q, d FROM unnest(public.core_index_terms(b)) t ON CONFLICT DO NOTHING;
  ELSE
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = s AND a.dst = d AND a.kind BETWEEN 2 AND 3)
       OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = d AND c.kind = 5 AND c.anc = s) THEN RETURN NULL; END IF;
    SELECT body INTO b FROM public.node WHERE id = d FOR SHARE;
    DELETE FROM public.search_idx WHERE key = s AND term = ANY (public.core_index_terms(b)) AND node = d;
  END IF;
  RETURN NULL;
END$$;
CREATE OR REPLACE FUNCTION search_in_add() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM added WHERE kind = 5 ORDER BY 1) x;
  INSERT INTO public.search_idx (key, term, seq, node)
    SELECT x.anc, t, n.seq, x.node FROM (SELECT DISTINCT node, anc FROM added WHERE kind = 5) x,
           LATERAL (SELECT body, seq FROM public.node WHERE id = x.node FOR SHARE) n, unnest(public.core_index_terms(n.body)) t
  ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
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
  RETURN NULL;
END$$;

-- 3b. The fill: the next `lim` nodes by id past upto, each under every key it has, get what the writers above give a node: its seq on
--     every word entry made before this step, and every term core_index_terms names that is missing (the derived terms). It first gets the
--     writers' per-pair locks in their order, then the bodies FOR SHARE (as search_in_drop does), and reads the keys again under them,
--     so a grant or `in` that goes meanwhile leaves no entry behind. One fill at a time (one more advisory lock, tried, never waited on).
--     Returns the entries it changed, 0 when another fill has the lock, NULL once done (nothing left; it writes done). A node made
--     after this step needs nothing (its writers gave every entry its seq); the fill passes over it all the same.
--     Who runs it: brain-api's change listener, the one with the leader lock (core/api/listen.py), a few batches every SCHEMA_S.
CREATE FUNCTION core_search_fill(lim int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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
    SELECT k AS key, n.id AS node, n.seq, n.body FROM public.node n, unnest(public.core_search_keys(n.id)) k WHERE n.id = ANY (ns);
  WITH u AS (UPDATE public.search_idx s SET seq = p.seq FROM pg_temp.core_search_fp p, unnest(public.core_terms(p.body)) t(term)
              WHERE s.key = p.key AND s.term = t.term AND s.node = p.node AND s.seq IS NULL RETURNING 1)
  SELECT count(*) INTO a FROM u;
  WITH i AS (INSERT INTO public.search_idx (key, term, seq, node) SELECT p.key, t, p.seq, p.node FROM pg_temp.core_search_fp p,
                                                                          unnest(public.core_index_terms(p.body)) t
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
REVOKE ALL ON FUNCTION core_search_fill(int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_search_fill(int) TO core_app;

-- 3c. While the fill runs (not done), find reads each key's candidates from what the index is built from, so they are the entries the
--     filled index has: a leading word, from that word's entries (every writer keeps every word entry, filled or not) with the
--     node's seq; a leading derived term, from the key's nodes (grants 2, 3 and `in`, as core_search_rebuilt) whose derived terms name
--     it. Every further term: a word by its entry, a derived term from the body. Slower than the index, never different.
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
REVOKE ALL ON FUNCTION core_find_gap(uuid, text, text[]) FROM PUBLIC;

-- 4. core_find: the ids of one set, by seq. The set: nodes whose entries carry the leading term (the first word, else '#kind:<kind>',
--    else '#all') and every other named term under the same key; in the scope; that the caller may see (core_access); whose record
--    matches cond (core_when, predicate.v1). One call passes over at most `scan` entries per key, merged by seq, the first `scan` of
--    them (a number sets how much one read answers, never how much is seen); it answers what matched and, as a last line with id
--    NULL, the seq where it stopped, so the next call reads on past it. No last line: nothing is left. `ended` is taken and not read
--    yet: no node is ended until the end fact exists (it adds one line below). Scopes:
--      inside (a collection): the caller must see it, and then sees all in it at any depth (05); only nodes in it (closure kind 5)
--      held   (a group): the caller must be it or in it (core_groups); only nodes it has a live grant on, of kind hk (2, 3; NULL either)
--      neither: core_search's keys: the caller's side (itself, its groups, "all") and the collections that side has a live grant on
CREATE FUNCTION core_find(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                          below bigint, up boolean, lim int, scan int)
RETURNS TABLE (id uuid, seq bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[]; rid uuid[]; rs bigint[];
BEGIN
  IF me IS NULL OR coalesce(lim, 0) < 1 OR coalesce(scan, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))
     OR (words IS NOT NULL AND coalesce(cardinality(ws), 0) = 0) THEN RETURN; END IF;
  t1 := coalesce(ws[1], '#kind:' || kind, '#all');
  more := ws[2:] || CASE WHEN kind IS NOT NULL AND ws[1] IS NOT NULL THEN ARRAY['#kind:' || kind] ELSE '{}'::text[] END;
  IF inside IS NOT NULL THEN
    IF NOT public.core_may_see(inside) THEN RETURN; END IF;
    ks := ARRAY[inside];
  ELSIF held IS NOT NULL THEN
    IF NOT held = ANY (public.core_groups()) THEN RETURN; END IF;
    ks := ARRAY[held];
  ELSE
    ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
    ks := ks || ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                        AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                                      AND (a.until IS NULL OR a.until > now())));
  END IF;
  -- the candidates: per key the next `scan` entries past the cursor, read from the index in its own direction (two statements: an
  -- ORDER BY over a CASE would sort), one per node (DISTINCT ON seq), merged, the first `scan` in order
  IF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq > below ORDER BY g.seq LIMIT scan) y
        ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq < below ORDER BY g.seq DESC LIMIT scan) y
        ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF up THEN
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan) y
      ORDER BY y.seq LIMIT scan) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan) y
      ORDER BY y.seq DESC LIMIT scan) x;
  END IF;
  IF cn IS NULL THEN RETURN; END IF;
  SELECT array_agg(z.x ORDER BY z.i), array_agg(z.s ORDER BY z.i) INTO rid, rs FROM (
    SELECT c.x, c.s, c.i FROM unnest(cn, cs) WITH ORDINALITY c(x, s, i), public.core_access(cn) a, public.node v
     WHERE a.id = c.x AND v.id = c.x
       AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
       AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                      AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
       AND (cond IS NULL OR public.core_when(json_build_object('record', CASE WHEN public.b2_json(v.body) IS NOT NULL THEN v.body::json END), cond, now()))
     ORDER BY c.i LIMIT lim) z;
  RETURN QUERY SELECT u.x, u.s FROM unnest(rid, rs) u(x, s);
  IF coalesce(cardinality(rid), 0) < lim AND cardinality(cn) = scan THEN RETURN QUERY SELECT NULL::uuid, cs[scan]; END IF;
END$$;

-- 5. core_find_sorted: the same set, every candidate read (no scan bound), in the order of `at` (f NULL) or of the record field f.
--    A field's values order as times when they are times (core_epoch: RFC 3339 with a zone, or an integer epoch as written), else as text
--    COLLATE "C"; present before absent; then seq. Past the cursor (ah: had a value, ae, av, aseq). More than `most` candidates
--    after the scope: SQLSTATE 54000, which the door answers 400 sort_ceiling, never a cut list.
CREATE FUNCTION core_find_sorted(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                                 f text, ah boolean, ae numeric, av text, aseq bigint, up boolean, lim int, most int)
RETURNS TABLE (id uuid, seq bigint, h boolean, e numeric, v text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
-- body: core_find's keys and candidates with no scan bound and no cursor (the set is read whole, at most most + 1 entries, else
-- RAISE ... USING ERRCODE = '54000'); core_find's filters; for each match h = value present, e = core_epoch(value), v = value text
-- (f NULL: h true, e = extract(epoch FROM node.at), v NULL); the matches past (ah, ae, av, aseq) in the order
-- h DESC, e DESC NULLS LAST, v COLLATE "C" DESC, seq DESC (each flipped when up), the first lim
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[];
BEGIN
  IF me IS NULL OR coalesce(lim, 0) < 1 OR coalesce(most, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))
     OR (words IS NOT NULL AND coalesce(cardinality(ws), 0) = 0) THEN RETURN; END IF;
  t1 := coalesce(ws[1], '#kind:' || kind, '#all');
  more := ws[2:] || CASE WHEN kind IS NOT NULL AND ws[1] IS NOT NULL THEN ARRAY['#kind:' || kind] ELSE '{}'::text[] END;
  IF inside IS NOT NULL THEN
    IF NOT public.core_may_see(inside) THEN RETURN; END IF;
    ks := ARRAY[inside];
  ELSIF held IS NOT NULL THEN
    IF NOT held = ANY (public.core_groups()) THEN RETURN; END IF;
    ks := ARRAY[held];
  ELSE
    ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
    ks := ks || ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                        AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                                      AND (a.until IS NULL OR a.until > now())));
  END IF;
  -- the candidates: per key every entry of the set, one per node (DISTINCT ON seq), at most most + 1 read; past most, refused
  IF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g LIMIT most + 1) y
      ORDER BY y.seq LIMIT most + 1) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         LIMIT most + 1) y
      ORDER BY y.seq LIMIT most + 1) x;
  END IF;
  IF coalesce(cardinality(cn), 0) > most THEN
    RAISE EXCEPTION 'find: more than % candidates to sort', most USING ERRCODE = '54000';
  END IF;
  IF cn IS NULL THEN RETURN; END IF;
  -- the matches with their order key: h, then e present (en) and e, then v, then seq, each coalesced so that one comparison of the
  -- five gives both the order and the place past the cursor; f NULL orders by the last write (node.at). One statement for both
  -- directions: up flips each key
  RETURN QUERY SELECT m.x, m.s, m.h, m.e, m.v FROM (
    SELECT c.x, c.s, o.h, o.e, o.v, o.e IS NOT NULL AS en, coalesce(o.e, 0) AS ec, coalesce(o.v, '') COLLATE "C" AS vc
      FROM unnest(cn, cs) c(x, s), public.core_access(cn) a, public.node n,
           LATERAL (SELECT CASE WHEN f IS NULL THEN true ELSE (public.b2_json(n.body) ->> f) IS NOT NULL END AS h,
                           CASE WHEN f IS NULL THEN extract(epoch FROM n.at) ELSE public.core_epoch(CASE WHEN public.b2_json(n.body) IS NOT NULL THEN n.body::json -> f END) END AS e,
                           CASE WHEN f IS NOT NULL THEN public.b2_json(n.body) ->> f END AS v) o
     WHERE a.id = c.x AND n.id = c.x
       AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
       AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                      AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
       AND (cond IS NULL OR public.core_when(json_build_object('record', CASE WHEN public.b2_json(n.body) IS NOT NULL THEN n.body::json END), cond, now()))) m
   WHERE ah IS NULL
      OR (up AND (m.h, m.en, m.ec, m.vc, m.s) > (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq))
      OR (NOT up AND (m.h, m.en, m.ec, m.vc, m.s) < (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq))
   ORDER BY CASE WHEN up THEN NOT m.h ELSE m.h END DESC, CASE WHEN up THEN NOT m.en ELSE m.en END DESC,
            CASE WHEN up THEN -m.ec ELSE m.ec END DESC, CASE WHEN up THEN NULL ELSE m.vc END DESC, CASE WHEN up THEN m.vc END,
            CASE WHEN up THEN -m.s ELSE m.s END DESC
   LIMIT lim;
END$$;
REVOKE ALL ON FUNCTION core_find(text, text, jsonb, uuid, uuid, smallint, boolean, bigint, boolean, int, int),
    core_find_sorted(text, text, jsonb, uuid, uuid, smallint, boolean, text, boolean, numeric, text, bigint, boolean, int, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_find(text, text, jsonb, uuid, uuid, smallint, boolean, bigint, boolean, int, int),
    core_find_sorted(text, text, jsonb, uuid, uuid, smallint, boolean, text, boolean, numeric, text, bigint, boolean, int, int) TO core_app;

-- 6. core_search keeps its signature and answers find with words: newest by seq, at most 500, no cursor here (the door reads on
--    through core_find); a query with no word answers nothing, as 12 did. Its one caller, reads.search, moves to core_find; this body
--    serves code of step compat_min..35.
CREATE OR REPLACE FUNCTION core_search(q text, lim int) RETURNS SETOF uuid LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.id FROM public.core_find(NULL, q, NULL, NULL, NULL, NULL, false, NULL, false,
                                    CASE WHEN cardinality(public.core_terms(q)) > 0 THEN least(greatest(coalesce(lim, 20), 0), 500) ELSE 0 END,
                                    2000) f WHERE f.id IS NOT NULL
$$;
-- core/sql/48-predicate.sql · predicate.v1 in SQL: core_when(ctx, w, t) answers what the worker's own evaluator (automations.py) answers on every case in
-- core/contracts/predicate.v1/golden (the core's 56_predicate.py runs both over them). ctx {"record": ...} as json, which keeps each number as
-- written; t is the clock for past, future and the windows. A path missing is SQL NULL; a present null is JSON null (exists is true), as
-- at_path's MISSING and None. A time is RFC 3339 with a zone, or an integer epoch written without exponent or fraction: 1e3 and 1000.0
-- are not times, as epoch() refuses the float json.loads gives for them (jsonb would write 1e3 as 1000, so the record is read as json).
-- A time has at most 6 fraction digits: one with more is no time here and in epoch() (datetime keeps 6, timestamptz rounds the
-- rest), and find's check refuses one in a where. Equality is jsonb's at any depth: true is never 1, false never 0.
SET ROLE core_owner;
CREATE FUNCTION core_epoch(x json) RETURNS numeric LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE
    WHEN json_typeof(x) = 'number' AND (x #>> '{}') !~ '[.eE]' THEN (x #>> '{}')::numeric             -- an integer epoch, as written
    WHEN json_typeof(x) = 'string'
         AND (x #>> '{}') ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$'
         AND substr(x #>> '{}', 18, 2) <> '60' AND pg_input_is_valid(x #>> '{}', 'timestamptz')
      THEN extract(epoch FROM (x #>> '{}')::timestamptz) END                                          -- RFC 3339 with a zone
$$;
CREATE FUNCTION core_cmp(o text, a jsonb, b jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE
    WHEN o = 'eq' THEN jsonb_typeof(a) = jsonb_typeof(b) AND a = b
    WHEN o = 'ne' THEN NOT (jsonb_typeof(a) = jsonb_typeof(b) AND a = b)
    WHEN o IN ('lt', 'le', 'gt', 'ge') THEN jsonb_typeof(a) = jsonb_typeof(b) AND CASE jsonb_typeof(a)
         WHEN 'number' THEN CASE o WHEN 'lt' THEN a::numeric < b::numeric WHEN 'le' THEN a::numeric <= b::numeric
                                   WHEN 'gt' THEN a::numeric > b::numeric ELSE a::numeric >= b::numeric END
         WHEN 'string' THEN CASE o WHEN 'lt' THEN (a #>> '{}') COLLATE "C" < (b #>> '{}') WHEN 'le' THEN (a #>> '{}') COLLATE "C" <= (b #>> '{}')
                                   WHEN 'gt' THEN (a #>> '{}') COLLATE "C" > (b #>> '{}') ELSE (a #>> '{}') COLLATE "C" >= (b #>> '{}') END
         ELSE false END
    WHEN o = 'in' THEN jsonb_typeof(b) = 'array' AND EXISTS (SELECT 1 FROM jsonb_array_elements(b) y WHERE jsonb_typeof(y) = jsonb_typeof(a) AND y = a)
    WHEN o = 'contains' THEN CASE jsonb_typeof(a)
         WHEN 'array' THEN EXISTS (SELECT 1 FROM jsonb_array_elements(a) y WHERE jsonb_typeof(y) = jsonb_typeof(b) AND y = b)
         WHEN 'string' THEN jsonb_typeof(b) = 'string' AND strpos(a #>> '{}', b #>> '{}') > 0 ELSE false END
    WHEN o = 'starts_with' THEN jsonb_typeof(a) = 'string' AND jsonb_typeof(b) = 'string' AND starts_with(a #>> '{}', b #>> '{}')
    ELSE false END
$$;
CREATE FUNCTION core_when(ctx json, w jsonb, t timestamptz) RETURNS boolean LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE j text; i jsonb; r boolean; x json; o text; e numeric; now_s numeric := extract(epoch FROM t);
BEGIN
  IF w IS NULL OR w = '{}'::jsonb THEN RETURN true; END IF;
  j := CASE WHEN w ? 'all' THEN 'all' ELSE 'any' END;
  FOR i IN SELECT jsonb_array_elements(w -> j) LOOP
    IF i ? 'all' OR i ? 'any' THEN r := public.core_when(ctx, i, t);
    ELSE
      x := ctx #> string_to_array(i ->> 'path', '.'); o := i ->> 'op';
      e := CASE WHEN o IN ('past', 'future', 'past_within', 'future_within') AND x IS NOT NULL THEN public.core_epoch(x) END;
      r := CASE
        WHEN o = 'exists' THEN x IS NOT NULL
        WHEN o = 'missing' THEN x IS NULL
        WHEN x IS NULL THEN false
        WHEN o = 'past' THEN coalesce(e <= now_s, false)
        WHEN o = 'future' THEN coalesce(e > now_s, false)
        WHEN o = 'past_within' THEN coalesce(e <= now_s AND e >= now_s - (i ->> 'value')::numeric, false)
        WHEN o = 'future_within' THEN coalesce(e > now_s AND e <= now_s + (i ->> 'value')::numeric, false)
        ELSE public.core_cmp(o, x::jsonb, i -> 'value') END;
    END IF;
    IF j = 'all' AND NOT r THEN RETURN false; END IF;
    IF j = 'any' AND r THEN RETURN true; END IF;
  END LOOP;
  RETURN j = 'all';
END$$;
REVOKE ALL ON FUNCTION core_epoch(json), core_cmp(text, jsonb, jsonb), core_when(json, jsonb, timestamptz) FROM PUBLIC;
