-- What         the earlier text of each edit has a table of its own, node_rev, and an earlier text is read from one row of it
-- Rows         the table node_rev is new and empty; a fill, run a batch at a time by the drain, writes one row for each older edit record
--              that keeps the body before it. No row of node, link or fact is written, changed or deleted: the edit records go on keeping
--              the body before as they did
-- Access       nobody sees more or less. node_rev has no policy and no right for the application: only core_body_at and
--              core_confirm_record read it, with the checks they had, and an erase takes each row with the edit record it belongs to
-- Way back     the program of step 146, as it was: it calls the same functions and gets the same answers. Every earlier text is still on
--              its edit record; no step undoes this one
-- from_sql: 3770ab8cbcd3f837
-- compat_min: 56
-- locks_shared: node
SET ROLE core_owner;

CREATE TABLE node_rev (
  node uuid NOT NULL,
  rev  int  NOT NULL,                                   -- the revision the edit made
  by   uuid NOT NULL DEFAULT core_caller(),
  at   timestamptz NOT NULL DEFAULT now(),
  tx   xid8 NOT NULL DEFAULT pg_current_xact_id(),
  prev text NOT NULL,
  PRIMARY KEY (node, rev)
);
REVOKE ALL ON node_rev FROM PUBLIC;
CREATE FUNCTION core_edit_keeps_prev() RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT s.value FROM public.core_setting s WHERE s.key = 'edit_fact_keeps_prev'), 'true') = 'true' $$;

-- A row lives as long as the fact of its edit: when an erase takes the facts, the earlier texts go with them.
CREATE FUNCTION node_rev_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.node_rev r USING gone g
   WHERE g.source = 'core' AND g.body->>'op' = 'node.edit' AND r.node = g.node AND r.rev = (g.body->>'rev')::int;
  RETURN NULL;
END$$;
CREATE TRIGGER node_rev_gone AFTER DELETE ON fact REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION node_rev_gone();

CREATE FUNCTION core_node_rev_rebuilt() RETURNS TABLE (node uuid, rev int, by uuid, at timestamptz, tx xid8, prev text) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.node, (f.body->>'rev')::int, f.by, f.at, f.tx, f.body->>'prev' FROM public.fact f
   WHERE f.source = 'core' AND f.body->>'op' = 'node.edit' AND f.body ? 'prev'
$$;
-- missing: an edit that keeps its text has no row; no such edit: a row outlived its edit (an erase must leave none); differs: who, when,
-- the transaction or the text are not the edit's. A row of an edit whose record keeps no text is no fault.
CREATE FUNCTION core_node_rev_diff() RETURNS TABLE (node uuid, rev int, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(e.node, v.node), coalesce(e.rev, v.rev),
         CASE WHEN v.node IS NULL THEN 'missing' WHEN e.node IS NULL THEN 'no such edit' ELSE 'differs' END
    FROM (SELECT f.node, (f.body->>'rev')::int AS rev, f.by, f.at, f.tx, f.body->>'prev' AS prev FROM public.fact f
           WHERE f.source = 'core' AND f.body->>'op' = 'node.edit') e
    FULL JOIN public.node_rev v ON v.node = e.node AND v.rev = e.rev
   WHERE (v.node IS NULL AND e.prev IS NOT NULL) OR e.node IS NULL
      OR (v.node IS NOT NULL AND e.node IS NOT NULL
          AND ((v.by, v.at, v.tx) IS DISTINCT FROM (e.by, e.at, e.tx) OR (e.prev IS NOT NULL AND v.prev IS DISTINCT FROM e.prev)))
$$;
-- A row the fill has not made yet is no fault.
CREATE FUNCTION core_node_rev_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_node_rev_diff() d
   WHERE d.what <> 'missing' OR EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'node_rev_filled') $$;
-- Puts each differing row right from its edit record; a row whose edit keeps no text is left as it is, unless its edit is gone.
CREATE FUNCTION core_node_rev_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  LOCK TABLE public.node, public.fact IN SHARE ROW EXCLUSIVE MODE;   -- reads go on, writes wait
  CREATE TEMP TABLE core_node_rev_rb ON COMMIT DROP AS
    SELECT DISTINCT ON (d.node, d.rev) d.node, d.rev, d.what, f.by, f.at, f.tx, f.body->>'prev' AS prev
      FROM public.core_node_rev_diff() d
      LEFT JOIN public.fact f ON f.node = d.node AND f.source = 'core' AND f.body->>'op' = 'node.edit' AND (f.body->>'rev')::int = d.rev
                                 AND f.body ? 'prev'
     ORDER BY d.node, d.rev, f.id DESC;
  DELETE FROM public.node_rev v USING pg_temp.core_node_rev_rb d
   WHERE v.node = d.node AND v.rev = d.rev AND (d.what = 'no such edit' OR d.prev IS NOT NULL);
  INSERT INTO public.node_rev (node, rev, by, at, tx, prev) SELECT d.node, d.rev, d.by, d.at, d.tx, d.prev FROM pg_temp.core_node_rev_rb d
   WHERE d.prev IS NOT NULL;
  SELECT count(*) INTO c FROM pg_temp.core_node_rev_rb d WHERE d.what = 'no such edit' OR d.prev IS NOT NULL;
  DROP TABLE pg_temp.core_node_rev_rb;
  RETURN c;
END$$;

CREATE OR REPLACE FUNCTION core_node_rev_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; i bigint; pos jsonb; ln uuid; li bigint; nn uuid; ni bigint;
BEGIN
  IF NOT public.core_fill_may() THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  IF EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'node_rev_filled') THEN RETURN 0; END IF;
  INSERT INTO public.core_setting (key, value) VALUES ('node_rev_fill', '{}') ON CONFLICT (key) DO NOTHING;   -- the first call begins it
  SELECT s.value INTO pos FROM public.core_setting s WHERE s.key = 'node_rev_fill' FOR UPDATE SKIP LOCKED;   -- one fill at a time
  IF NOT FOUND OR pos->>'stop' = 'true' THEN RETURN 0; END IF;
  ln := coalesce(pos->>'node', '00000000-0000-0000-0000-000000000000')::uuid; li := coalesce((pos->>'id')::bigint, 0);
  LOOP
    SELECT f.node, f.id INTO nn, ni FROM public.fact f WHERE (f.node, f.id) > (ln, li) ORDER BY f.node, f.id OFFSET 1999 LIMIT 1;
    WITH e AS (SELECT f.node, (f.body->>'rev')::int AS rev, f.by, f.at, f.tx, f.body->>'prev' AS prev FROM public.fact f
                WHERE (f.node, f.id) > (ln, li) AND (nn IS NULL OR (f.node, f.id) <= (nn, ni))
                  AND f.source = 'core' AND f.body->>'op' = 'node.edit' AND f.body ? 'prev'
                FOR SHARE OF f SKIP LOCKED)
    INSERT INTO public.node_rev (node, rev, by, at, tx, prev) SELECT e.node, e.rev, e.by, e.at, e.tx, e.prev FROM e
      ON CONFLICT (node, rev) DO NOTHING;
    GET DIAGNOSTICS i = ROW_COUNT; c := c + i;
    IF nn IS NULL THEN
      DELETE FROM public.core_setting WHERE key = 'node_rev_fill';
      INSERT INTO public.core_setting (key, value) VALUES ('node_rev_filled', 'true') ON CONFLICT (key) DO NOTHING;
      RETURN c;
    END IF;
    ln := nn; li := ni;
    UPDATE public.core_setting SET value = jsonb_build_object('node', ln, 'id', li) WHERE key = 'node_rev_fill';
    EXIT WHEN extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms;
  END LOOP;
  RETURN c;
END$$;


CREATE OR REPLACE FUNCTION core_confirm_record(node uuid, choice text, request_rev int, approves_node uuid, approves_rev int, approves_sha256 text,
  type_node uuid, type_rev int) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint; via text := current_setting('core.via', true); me uuid := public.core_caller();
BEGIN
  IF via IS DISTINCT FROM 'confirm' THEN
    RAISE EXCEPTION 'a confirm comes only from the confirm door' USING ERRCODE = '42501';
  END IF;
  IF me IS NULL OR node IS NULL OR NOT public.core_may_change(node) THEN
    RAISE EXCEPTION 'may not confirm on this node' USING ERRCODE = '42501';
  END IF;
  IF choice IS NULL OR length(choice) NOT BETWEEN 1 AND 40 OR choice ~ '[[:cntrl:]]' OR request_rev IS NULL OR request_rev < 1
     OR (approves_sha256 IS NOT NULL AND approves_sha256 !~ '^[0-9a-f]{64}$')
     OR ((approves_node IS NULL) <> (approves_rev IS NULL) OR (approves_node IS NULL) <> (approves_sha256 IS NULL))
     OR (approves_rev IS NOT NULL AND approves_rev < 1) OR type_node IS NULL OR type_rev IS NULL OR type_rev < 1 THEN
    RAISE EXCEPTION 'a confirm names a choice, the revision read and, if any, what it approves' USING ERRCODE = '22023';
  END IF;
  -- the closing edit: this node is now at request_rev + 1, and that edit was made in this transaction by this caller
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = core_confirm_record.node AND n.rev = request_rev + 1)
     OR NOT EXISTS (SELECT 1 FROM public.node_rev v WHERE v.node = core_confirm_record.node AND v.rev = request_rev + 1
                     AND v.tx = pg_current_xact_id() AND v.by = me) THEN
    RAISE EXCEPTION 'a confirm goes with its own edit of the node, in the same act' USING ERRCODE = '42501';
  END IF;
  -- what it approves and the Type that said what an answer is: exactly as they stand now, in this act (review findings 1 and 6)
  IF approves_node IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = approves_node AND n.rev = approves_rev
       AND public.core_may_see(n.id) AND encode(sha256(convert_to(n.body, 'UTF8')), 'hex') = approves_sha256) THEN
    RAISE EXCEPTION 'what it approves is not at the revision and bytes that were confirmed' USING ERRCODE = '42501';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = type_node AND n.rev = type_rev AND public.core_may_see(n.id)) THEN
    RAISE EXCEPTION 'the answer''s definition is not at the revision that was read' USING ERRCODE = '42501';
  END IF;
  IF EXISTS (SELECT 1 FROM public.fact f WHERE f.node = core_confirm_record.node AND f.source = 'confirm' AND f.tx = pg_current_xact_id()) THEN
    RAISE EXCEPTION 'one confirm per act' USING ERRCODE = '42501';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (core_confirm_record.node,
    jsonb_build_object('op', 'confirm', 'choice', choice, 'request_rev', request_rev, 'approves_node', approves_node,
                       'approves_rev', approves_rev, 'approves_sha256', approves_sha256, 'type_node', type_node, 'type_rev', type_rev,
                       'via', via), 'confirm')
  RETURNING id INTO r;
  RETURN r;
END$$;

CREATE OR REPLACE FUNCTION core_body_at(x uuid, r int) RETURNS TABLE (b text, h text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE cur int; t text; e jsonb; k int; want int; ok boolean := true; hk text;
BEGIN
  SELECT n.body, n.rev INTO t, cur FROM public.node n WHERE n.id = x;
  IF NOT FOUND OR r IS NULL OR r < 1 OR r > cur OR NOT public.core_may_change(x) THEN RETURN; END IF;
  IF r = cur THEN b := t; ELSE SELECT v.prev INTO b FROM public.node_rev v WHERE v.node = x AND v.rev = r + 1; END IF;
  IF b IS NOT NULL THEN h := encode(sha256(convert_to(b, 'UTF8')), 'hex'); RETURN NEXT; RETURN; END IF;
  want := cur;                                                           -- the revision the next record must leave
  FOR e IN SELECT f.body FROM public.fact f WHERE f.node = x AND f.source = 'core' AND f.body->>'op' = 'node.edit'
             AND (f.body->>'rev')::int > r ORDER BY f.id DESC LOOP
    k := (e->>'rev')::int;
    IF k = r + 1 AND e ? 'prev' THEN
      b := e->>'prev'; h := encode(sha256(convert_to(b, 'UTF8')), 'hex'); RETURN NEXT; RETURN;
    END IF;
    IF ok THEN
      IF k <> want THEN ok := false;                                     -- a record gone: no undo past it
      ELSE
        t := public.core_undo(t, e); want := want - 1;
        IF t IS NULL OR (e ? 'hash' AND encode(sha256(convert_to(t, 'UTF8')), 'hex') IS DISTINCT FROM e->>'hash') THEN ok := false; END IF;
      END IF;
    END IF;
    IF k = r + 1 THEN hk := e->>'hash'; EXIT; END IF;
  END LOOP;
  IF ok AND want = r THEN b := t; h := encode(sha256(convert_to(t, 'UTF8')), 'hex'); ELSE b := NULL; h := hk; END IF;
  RETURN NEXT;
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
    PERFORM public.core_consent_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_names_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_node_rev_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    IF tm THEN
      PERFORM public.core_timing_add('core_search_drain.terms', mt);
      PERFORM public.core_timing_add('core_search_drain.insert', mi);
    END IF;
  END IF;
  RETURN QUERY SELECT ARRAY(SELECT DISTINCT u FROM unnest(got) u),
                      (SELECT count(*) FROM (SELECT 1 FROM public.search_pending LIMIT 10000) c),
                      (SELECT round(extract(epoch FROM now() - p.at)::numeric, 1) FROM public.search_pending p ORDER BY p.at LIMIT 1);
END$$;

GRANT INSERT ON node_rev TO core_rec;
GRANT EXECUTE ON FUNCTION core_edit_keeps_prev() TO core_rec;

-- the writer of edit records belongs to core_rec (records/writers.sql)
RESET ROLE;
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
SET LOCAL ROLE core_rec;
CREATE OR REPLACE FUNCTION node_rec() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE kk jsonb := nullif(current_setting('core.key', true), '')::jsonb;
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF kk IS NOT NULL AND NEW.id IS DISTINCT FROM (CASE WHEN kk ? 'space' THEN public.core_space_key_id((kk->>'space')::uuid, kk->>'key')
                                                       ELSE public.core_key_id_of(public.core_caller(), kk->>'key') END) THEN
      kk := NULL;
    END IF;
    INSERT INTO public.fact (node, body, source) VALUES (NEW.id, jsonb_build_object('op', 'node.create', 'rev', NEW.rev)
      || CASE WHEN kk IS NULL THEN '{}'::jsonb ELSE jsonb_strip_nulls(jsonb_build_object('key', kk->>'key', 'space', kk->>'space')) END, 'core');
  ELSE
    INSERT INTO public.node_rev (node, rev, prev) VALUES (NEW.id, NEW.rev, OLD.body);
    INSERT INTO public.fact (node, body, source) VALUES (NEW.id, jsonb_build_object('op', 'node.edit', 'rev', NEW.rev)
      || CASE WHEN public.core_edit_keeps_prev() THEN jsonb_build_object('prev', OLD.body) ELSE '{}'::jsonb END, 'core');
  END IF;
  RETURN NULL;
END$$;
SET LOCAL ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
