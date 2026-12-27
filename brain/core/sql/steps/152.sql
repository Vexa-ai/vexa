-- What         the consent fill walks the facts by id, not by transaction number: on a database restored from a copy the copy's numbers
--              lie ahead of the new server's, and a walk by them stopped before the consents written since. The fill of schedules'
--              rows keeps its place by automation id and ends past the last one, not at a page with nothing to write. The search
--              drain with a negative ms drains the queue alone, so the fills can rest while new words are indexed
--              This step gives the consent fill, the schedules' fill and the two fills of the heads and of the old index their first line
--              IF NOT core_fill_may(held => false) THEN RETURN 0: core_fill_may is made by step 147; these fills are not held by fills_on
-- Rows         no row is written, changed or deleted: a function is replaced
-- Access       nobody gains or loses a right to a record
-- Way back     the image before on this database: its function finds no transaction number in the fill's place and walks again from the newest; the
--              schedules' fill of before starts from the first automation again and writes nothing twice; the image before never
--              asks the drain with a negative ms
-- from_sql: 3770ab8cbcd3f837
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_consent_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; v jsonb; wid bigint; i bigint; old timestamptz; walked boolean;
        who uuid[]; batch public.fact[];
BEGIN
  IF NOT public.core_fill_may(held => false) THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  IF public.core_consents_filled() THEN
    DELETE FROM public.consent_open o WHERE o.consent IN (SELECT x.consent FROM public.consent_open x WHERE x.until <= now() LIMIT 500);
    DELETE FROM public.consent_used u WHERE (u.who, u.consent) IN
      (SELECT x.who, x.consent FROM public.consent_used x WHERE x.at < now() - interval '8 days' LIMIT 500);
    RETURN NULL;
  END IF;
  IF coalesce(ms, 0) <= 0 THEN RETURN 0; END IF;
  LOOP
    INSERT INTO public.core_setting (key, value) VALUES ('consent_fill', jsonb_build_object('since', now(), 'done', false)) ON CONFLICT (key) DO NOTHING;
    SELECT s.value INTO v FROM public.core_setting s WHERE s.key = 'consent_fill' FOR UPDATE;
    IF (v->>'stop')::boolean THEN RETURN c; END IF;
    IF public.core_consents_filled() THEN
      UPDATE public.core_setting SET value = '{"done": true}' WHERE key = 'consent_fill'; RETURN NULL;
    END IF;
    wid := (v->>'id')::bigint;   -- by id, not by tx: on a database restored from a copy the copy's tx lie ahead of the new server's
    IF wid IS NULL THEN SELECT f.id + 1 INTO wid FROM public.fact f ORDER BY f.id DESC LIMIT 1; END IF;
    batch := ARRAY(SELECT x FROM public.fact x WHERE x.id < wid ORDER BY x.id DESC LIMIT 5000);
    i := cardinality(batch);
    SELECT array_agg(DISTINCT b.node) FILTER (WHERE public.core_consent_until(b) > now()), max(b.at) INTO who, old FROM unnest(batch) b;
    IF i > 0 THEN wid := batch[i].id; END IF;
    IF coalesce((v->>'pass')::int, 1) = 1 THEN
      INSERT INTO public.consent_used SELECT b.node, public.core_consent_named(b), b.at FROM unnest(batch) b
       WHERE b.source = 'consent-used' AND public.core_consent_named(b) IS NOT NULL ON CONFLICT DO NOTHING;
    ELSE
      PERFORM 1 FROM public.node n WHERE n.id = ANY (who) ORDER BY n.id FOR SHARE OF n;
      WITH made AS (
        INSERT INTO public.consent_open SELECT b.id, b.node, b.body->>'group', public.core_consent_until(b) FROM unnest(batch) b
         WHERE public.core_consent_until(b) > now()
           AND NOT EXISTS (SELECT 1 FROM public.consent_used u WHERE u.who = b.node AND u.consent = b.id)
        ON CONFLICT DO NOTHING RETURNING 1)
      SELECT c + count(*) INTO c FROM made;
    END IF;
    walked := i = 0 OR old < (v->>'since')::timestamptz - interval '8 days';
    UPDATE public.core_setting SET value = CASE
      WHEN NOT walked THEN value || jsonb_build_object('id', wid)
      WHEN coalesce((v->>'pass')::int, 1) = 1 THEN value - 'id' || '{"pass": 2}'
      ELSE '{"done": true}' END WHERE key = 'consent_fill';   -- an ended fill leaves what a new brain has
    IF walked AND coalesce((v->>'pass')::int, 1) = 2 THEN RETURN c; END IF;
    IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION core_run_due_fill_more(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n int; after uuid; last uuid;
BEGIN
  IF NOT public.core_fill_may(held => false) THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  PERFORM public.core_run_worker();
  IF EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'run_due_filled') THEN RETURN NULL; END IF;
  IF coalesce(lim, 0) < 1 THEN RETURN 0; END IF;
  SELECT (s.value->>'after')::uuid INTO after FROM public.core_setting s WHERE s.key = 'run_due_fill';
  WITH page AS MATERIALIZED (
    SELECT h.node FROM public.node_head h WHERE h.kind = 'Automation' AND (after IS NULL OR h.node > after) ORDER BY h.node LIMIT least(lim, 1000)),
  made AS (
    INSERT INTO public.run_due (automation, schedule, since)
    SELECT x.id, x.s, x.at FROM (
      SELECT n.id, n.at, public.core_run_schedule(public.b2_json(n.body)->'trigger') AS s
        FROM page p JOIN public.node n ON n.id = p.node WHERE NOT EXISTS (SELECT 1 FROM public.run_due d WHERE d.automation = p.node)) x
     WHERE x.s IS NOT NULL
    ON CONFLICT (automation) DO NOTHING RETURNING 1)
  SELECT (SELECT count(*) FROM made), (SELECT p.node FROM page p ORDER BY p.node DESC LIMIT 1) INTO n, last;
  IF last IS NULL THEN
    DELETE FROM public.core_setting WHERE key = 'run_due_fill';
    INSERT INTO public.core_setting (key, value) VALUES ('run_due_filled', 'true') ON CONFLICT (key) DO NOTHING;
    RETURN NULL;
  END IF;
  INSERT INTO public.core_setting (key, value) VALUES ('run_due_fill', jsonb_build_object('after', last))
    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
  RETURN n;
END$$;

CREATE OR REPLACE FUNCTION core_search_drain(lim int, ms int) RETURNS TABLE (nodes uuid[], queued bigint, oldest_s numeric) LANGUAGE plpgsql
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
    IF coalesce(ms, 0) >= 0 THEN   -- a negative ms drains the queue alone: the fills rest
    PERFORM public.core_head_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_order_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_consent_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_names_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_node_rev_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_now_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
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

-- the heads' fill and the old index's fill ask core_fill_may() first, as every fill does
CREATE OR REPLACE FUNCTION core_head_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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
CREATE OR REPLACE FUNCTION core_search_fill(lim int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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
