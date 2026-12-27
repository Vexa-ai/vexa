-- What         a record's present beside its history: one row a record (live or ended, kind, edits, what people set on it) and one
--              row a record and writer (made, edits, caused, statements)
-- Rows         two tables are new, node_now and node_hand, with rows for every record made from now on. No row of node, link or
--              fact is written, changed or deleted. The fill that makes the rows of older records from their history is switched on here (one row in
--              core_setting) and runs in batches beside the work through the search drain;
--              until it is done a record's answer reads the history of a record that has no row. No table that exists gains a key or a
--              constraint: a plain trigger takes a deleted record's rows
-- Access       nobody sees more or less: the tables have no policy and the application no right on them. A record's present is read
--              through core_now_of, only for the records the caller may see, and changed only through four functions that ask the
--              right to change the record first
-- Way back     the program of step 146, as it was: nothing it runs reads the tables, and its triggers keep writing the rows it does not
--              read. No step undoes this one
-- locks_shared: node node_end fact
-- from_sql: 3770ab8cbcd3f837
-- compat_min: 56
SET ROLE core_owner;

-- What a record is now, beside its history: one narrow row a record (node_now: live or ended, its kind, how often it was edited, what
-- people set on it), and one row a record and writer (node_hand: whether that hand made it, how many revisions it wrote, how many of them
-- under an automation's cause, how many statements it made on it). Triggers keep both in the transaction of the act, so a question about
-- a record's present or its hands reads rows and not its facts.
-- Only the functions here read the tables: they have no policy and the application has no right on them.

-- state: 1 live, 4 ended, since state_at (2 stale and 3 archived are kept free for the sweeps that will set them)
-- kind ('' when the body names none), first_by, edits, was_permission, state: derived from the history, and checked against it
-- checked_at, holds_until, replaced_by, pinned: set by people through the doors below; nothing in the history says them
-- used_on, archive_on, check_on, fits: no writer yet
CREATE TABLE node_now (
  node           uuid PRIMARY KEY,
  kind           text NOT NULL DEFAULT '',
  state          smallint NOT NULL DEFAULT 1 CHECK (state BETWEEN 1 AND 4),
  state_at       timestamptz NOT NULL DEFAULT now(),
  first_by       uuid NOT NULL,
  edits          int NOT NULL DEFAULT 0,
  was_permission boolean NOT NULL DEFAULT false,
  used_on        date,
  archive_on     date,
  check_on       date,
  checked_at     timestamptz,
  holds_until    timestamptz,
  replaced_by    uuid,
  pinned         boolean NOT NULL DEFAULT false,
  fits           int
);
CREATE INDEX node_now_due ON node_now (kind, state, used_on) WHERE NOT pinned;
CREATE INDEX node_now_check ON node_now (check_on) WHERE check_on IS NOT NULL;
REVOKE ALL ON node_now FROM PUBLIC;

-- A writer keeps its id here as the facts keep it: after an erase it is the tombstone's id. A row whose counts all come to nothing goes.
CREATE TABLE node_hand (
  node    uuid NOT NULL,
  by      uuid NOT NULL,
  made    boolean NOT NULL DEFAULT false,
  edits   int NOT NULL DEFAULT 0,        -- revisions this hand wrote
  caused  int NOT NULL DEFAULT 0,        -- of them, under an automation's cause
  said    int NOT NULL DEFAULT 0,        -- statements (facts of any source but core) by this hand
  made_tx xid8,                          -- the transaction that made the record, on the maker's row
  PRIMARY KEY (node, by)
);
REVOKE ALL ON node_hand FROM PUBLIC;

-- ---- What the history says, read from node, node_end and fact; ids NULL: every record
-- A body that names the kind Grant: what core_is_permission (access/lost-rights.sql) reads in an earlier text
CREATE FUNCTION core_is_grant_body(b text) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN b LIKE '%Grant%' OR strpos(b, chr(92) || 'u') > 0 THEN coalesce(public.b2_json(b)->>'kind' = 'Grant', false) ELSE false END $$;
CREATE FUNCTION core_kind_text(b text) RETURNS text LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(public.b2_json(b)->>'kind', '') $$;

CREATE FUNCTION core_node_now_rebuilt(ids uuid[] DEFAULT NULL) RETURNS TABLE (node uuid, kind text, state smallint, state_at timestamptz,
  first_by uuid, edits int, was_permission boolean) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.id, public.core_kind_text(n.body), CASE WHEN e.node IS NULL THEN 1 ELSE 4 END::smallint, coalesce(e.at, c.at, n.at),
         coalesce(c.by, (SELECT k.holder FROM public.core_creator k WHERE k.node = n.id), n.by), n.rev - 1,
         EXISTS (SELECT 1 FROM public.fact f WHERE f.node = n.id AND f.source = 'core' AND f.body->>'op' = 'node.edit'
                    AND public.core_is_grant_body(f.body->>'prev'))
    FROM public.node n
    LEFT JOIN public.node_end e ON e.node = n.id
    LEFT JOIN LATERAL (SELECT f.by, f.at FROM public.fact f WHERE f.node = n.id AND f.source = 'core' AND f.body->>'op' = 'node.create'
                        ORDER BY f.id LIMIT 1) c ON true
   WHERE ids IS NULL OR n.id = ANY (ids)
$$;
CREATE FUNCTION core_node_hand_rebuilt(ids uuid[] DEFAULT NULL) RETURNS TABLE (node uuid, by uuid, made boolean, edits int, caused int,
  said int, made_tx xid8) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.node, f.by, coalesce(bool_or(h.op = 'node.create'), false), (count(*) FILTER (WHERE h.op = 'node.edit'))::int,
         (count(*) FILTER (WHERE h.op = 'node.edit' AND f.body ? 'cause'))::int, (count(*) FILTER (WHERE f.source <> 'core'))::int,
         min(f.tx) FILTER (WHERE h.op = 'node.create')
    FROM public.fact f CROSS JOIN LATERAL (SELECT CASE WHEN f.source = 'core' THEN f.body->>'op' END AS op) h
   WHERE (ids IS NULL OR f.node = ANY (ids)) AND (f.source <> 'core' OR h.op IN ('node.create', 'node.edit'))
   GROUP BY f.node, f.by
$$;

-- ---- The present for a record's answer: the records the caller may see, and no replacement it may not see
CREATE FUNCTION core_now_of(ids uuid[]) RETURNS TABLE (node uuid, state smallint, checked_at timestamptz, holds_until timestamptz,
  replaced_by uuid, pinned boolean) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT v.id, coalesce(w.state, r.state), w.checked_at, w.holds_until,
         CASE WHEN public.core_may_see(w.replaced_by) THEN w.replaced_by END, coalesce(w.pinned, false)
    FROM unnest((SELECT public.core_may_see_any(ids))) AS v(id)
    LEFT JOIN public.node_now w ON w.node = v.id
    LEFT JOIN LATERAL (SELECT x.state FROM public.core_node_now_rebuilt(ARRAY[v.id]) x WHERE w.node IS NULL) r ON true
$$;

-- ---- The doors: each asks the right to change the record first
CREATE FUNCTION core_now_row(n uuid) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF n IS NULL OR NOT public.core_may_change(n) THEN
    RAISE EXCEPTION 'caller % may not change node %', public.core_caller(), n USING ERRCODE = '42501';
  END IF;
  PERFORM 1 FROM public.node WHERE id = n FOR UPDATE;                     -- no write of n comes between its history and its rows
  PERFORM public.core_now_touch(n);
  RETURN n;
END$$;

CREATE FUNCTION core_pin(n uuid, pin boolean) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  UPDATE public.node_now SET pinned = pin WHERE node = public.core_now_row(n) $$;
CREATE FUNCTION core_checked(n uuid) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  UPDATE public.node_now SET checked_at = now() WHERE node = public.core_now_row(n) $$;
CREATE FUNCTION core_holds_until(n uuid, t timestamptz) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  UPDATE public.node_now SET holds_until = t WHERE node = public.core_now_row(n) $$;
-- The record that replaces n must be one the caller may see: an id is never stored where it would point at what the caller cannot read.
CREATE FUNCTION core_replaced_by(n uuid, r uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF r IS NOT NULL AND (r = n OR NOT public.core_may_see(r)) THEN
    RAISE EXCEPTION 'a record is replaced by another one the caller may see' USING ERRCODE = '22023';
  END IF;
  UPDATE public.node_now SET replaced_by = r WHERE node = public.core_now_row(n);
END$$;

-- ---- The writers: every change of a record keeps its rows, in the transaction of the change
-- A record with no row it can see gets its rows from the history it sees first, and the change is then already in them: true. When the
-- fill made the rows after the writer's snapshot was taken (a repeatable-read transaction), they are there but unseen: the insert then
-- refuses with 40001, and the write is asked again, never applied to nothing.
CREATE FUNCTION core_now_touch(n uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE c int;
BEGIN
  IF EXISTS (SELECT 1 FROM public.node_now w WHERE w.node = n) THEN RETURN false; END IF;
  INSERT INTO public.node_now (node, kind, state, state_at, first_by, edits, was_permission)
    SELECT r.* FROM public.core_node_now_rebuilt(ARRAY[n]) r ON CONFLICT (node) DO NOTHING;
  GET DIAGNOSTICS c = ROW_COUNT;
  IF c = 0 THEN RETURN false; END IF;
  INSERT INTO public.node_hand SELECT r.* FROM public.core_node_hand_rebuilt(ARRAY[n]) r;
  RETURN true;
END$$;

-- A record made: its row. Edited: its count, its kind, and whether the text it leaves was a permission.
CREATE FUNCTION node_now_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    INSERT INTO public.node_now (node, kind, state_at, first_by, edits) VALUES (NEW.id, public.core_kind_text(NEW.body), NEW.at, NEW."by", NEW.rev - 1)
      ON CONFLICT (node) DO NOTHING;
  ELSE
    PERFORM public.core_now_touch(NEW.id);
    UPDATE public.node_now w SET edits = NEW.rev - 1, kind = public.core_kind_text(NEW.body),
                                 was_permission = w.was_permission OR public.core_is_grant_body(OLD.body)
     WHERE w.node = NEW.id;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER node_now_keep AFTER INSERT OR UPDATE ON node FOR EACH ROW EXECUTE FUNCTION node_now_keep();

-- A record that goes takes its rows with it, in the same transaction: one pass for all the records a statement deletes.
CREATE FUNCTION node_now_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.node_now w USING gone g WHERE w.node = g.id;
  DELETE FROM public.node_hand h USING gone g WHERE h.node = g.id;
  RETURN NULL;
END$$;
CREATE TRIGGER node_now_gone AFTER DELETE ON node REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION node_now_gone();

-- An end and its undo, as node_end follows them (records/ends.sql)
CREATE FUNCTION node_now_end() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_now_touch(coalesce(NEW.node, OLD.node));
  IF TG_OP = 'INSERT' THEN UPDATE public.node_now SET state = 4, state_at = NEW.at WHERE node = NEW.node;
  ELSE UPDATE public.node_now SET state = 1, state_at = now() WHERE node = OLD.node;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER node_now_end AFTER INSERT OR DELETE ON node_end FOR EACH ROW EXECUTE FUNCTION node_now_end();

-- A hand: the facts that make, edit or state about a record, counted on the writer's row as they come, go, or change writer (an erase
-- hands what a person left on records that stay to "all").
CREATE FUNCTION node_hand_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE f public.fact := coalesce(NEW, OLD);
BEGIN
  IF f.source = 'core' AND coalesce(f.body->>'op', '') NOT IN ('node.create', 'node.edit') THEN RETURN NULL; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = f.node) OR public.core_now_touch(f.node) THEN RETURN NULL; END IF;
  IF TG_OP IN ('DELETE', 'UPDATE') THEN PERFORM public.core_hand_add(OLD, -1); END IF;
  IF TG_OP IN ('INSERT', 'UPDATE') THEN PERFORM public.core_hand_add(NEW, 1); END IF;
  RETURN NULL;
END$$;
CREATE FUNCTION core_hand_add(f public.fact, d int) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE op text := CASE WHEN f.source = 'core' THEN f.body->>'op' END;
BEGIN
  INSERT INTO public.node_hand AS h (node, by, made, edits, caused, said, made_tx)
    VALUES (f.node, f."by", coalesce(op = 'node.create', false) AND d > 0, CASE WHEN op = 'node.edit' THEN d ELSE 0 END,
            CASE WHEN op = 'node.edit' AND f.body ? 'cause' THEN d ELSE 0 END, CASE WHEN f.source <> 'core' THEN d ELSE 0 END,
            CASE WHEN op = 'node.create' AND d > 0 THEN f.tx END)
    ON CONFLICT (node, by) DO UPDATE SET
      made = CASE WHEN op = 'node.create' THEN d > 0 ELSE h.made END, made_tx = CASE WHEN op = 'node.create' THEN EXCLUDED.made_tx ELSE h.made_tx END,
      edits = h.edits + EXCLUDED.edits, caused = h.caused + EXCLUDED.caused, said = h.said + EXCLUDED.said;
  DELETE FROM public.node_hand h WHERE h.node = f.node AND h.by = f."by" AND NOT h.made AND h.edits = 0 AND h.said = 0;
END$$;
CREATE TRIGGER node_hand_i AFTER INSERT OR DELETE ON fact FOR EACH ROW EXECUTE FUNCTION node_hand_keep();
CREATE TRIGGER node_hand_u AFTER UPDATE OF by ON fact FOR EACH ROW WHEN (OLD."by" IS DISTINCT FROM NEW."by") EXECUTE FUNCTION node_hand_keep();

-- ---- The fill, for a database with records older than these tables
-- As the heads' fill (reading/heads.sql): whoever runs the database switches it on (core_now_fill_start) and off; the application may do
-- neither. While it is on, the search drain goes on with it in batches beside the work. A new database has the setting node_now_filled from the start.
CREATE FUNCTION core_now_filled() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'node_now_filled') $$;
CREATE OR REPLACE FUNCTION core_now_fill_start() RETURNS void LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  UPDATE public.core_setting SET value = value - 'stop' WHERE key = 'node_now_fill' $$;
CREATE OR REPLACE FUNCTION core_now_fill_stop() RETURNS void LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.core_setting (key, value) VALUES ('node_now_fill', '{"stop": true}')
  ON CONFLICT (key) DO UPDATE SET value = core_setting.value || '{"stop": true}' $$;
CREATE FUNCTION core_now_fill_left() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.node n WHERE NOT EXISTS (SELECT 1 FROM public.node_now w WHERE w.node = n.id) $$;

-- 500 records at a time, for about ms milliseconds, in id order: each record's row and its hands, from its history. A record that is
-- being written is left for a later call: the lock on the record keeps every writer of its history out until its rows are in. A call
-- that finds none left writes node_now_filled. Returns the records it filled.
CREATE OR REPLACE FUNCTION core_now_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; i bigint; after uuid; batch uuid[];
BEGIN
  IF NOT public.core_fill_may() THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  IF public.core_now_filled() THEN RETURN 0; END IF;
  INSERT INTO public.core_setting (key, value) VALUES ('node_now_fill', '{}') ON CONFLICT (key) DO NOTHING;   -- the first call begins it
  PERFORM 1 FROM public.core_setting s WHERE s.key = 'node_now_fill' AND NOT coalesce(s.value->>'stop' = 'true', false)
    FOR SHARE;                                                                     -- who holds it waits for this call
  IF NOT FOUND THEN RETURN 0; END IF;
  LOOP
    batch := ARRAY(SELECT x.id FROM public.node x WHERE (after IS NULL OR x.id > after)
                      AND NOT EXISTS (SELECT 1 FROM public.node_now w WHERE w.node = x.id) ORDER BY x.id LIMIT 500 FOR UPDATE OF x SKIP LOCKED);
    IF cardinality(batch) = 0 THEN
      EXIT WHEN after IS NULL;
      after := NULL;                                                               -- once more from the first, for those passed over
      CONTINUE;
    END IF;
    INSERT INTO public.node_now (node, kind, state, state_at, first_by, edits, was_permission)
      SELECT r.* FROM public.core_node_now_rebuilt(batch) r ON CONFLICT (node) DO NOTHING;
    GET DIAGNOSTICS i = ROW_COUNT;
    INSERT INTO public.node_hand SELECT r.* FROM public.core_node_hand_rebuilt(batch) r ON CONFLICT (node, by) DO NOTHING;
    c := c + i; after := batch[cardinality(batch)];
    IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
  END LOOP;
  IF public.core_now_fill_left() = 0 THEN
    DELETE FROM public.core_setting WHERE key = 'node_now_fill';
    INSERT INTO public.core_setting (key, value) VALUES ('node_now_filled', 'true') ON CONFLICT (key) DO NOTHING;
  END IF;
  RETURN c;
END$$;

-- ---- The tables against their history. When a live record became live again is not in the history: state_at is compared for an end
-- only. A record the fill has not reached has no rows yet, and that is no fault; a row whose record is gone always is.
CREATE FUNCTION core_node_now_diff() RETURNS TABLE (node uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.node, w.node), CASE WHEN w.node IS NULL THEN 'missing' WHEN r.node IS NULL THEN 'no such record' ELSE 'differs' END
    FROM public.core_node_now_rebuilt() r FULL JOIN public.node_now w ON w.node = r.node
   WHERE (w.node, w.kind, w.state, CASE WHEN w.state = 4 THEN w.state_at END, w.first_by, w.edits, w.was_permission)
         IS DISTINCT FROM (r.node, r.kind, r.state, CASE WHEN r.state = 4 THEN r.state_at END, r.first_by, r.edits, r.was_permission)
$$;
CREATE FUNCTION core_node_now_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_node_now_diff() d WHERE d.what <> 'missing' OR public.core_now_filled() $$;
CREATE FUNCTION core_node_hand_diff() RETURNS TABLE (node uuid, by uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.node, h.node), coalesce(r.by, h.by), CASE WHEN h.node IS NULL THEN 'missing' WHEN r.node IS NULL THEN 'no such hand' ELSE 'differs' END
    FROM public.core_node_hand_rebuilt() r FULL JOIN public.node_hand h ON h.node = r.node AND h.by = r.by
   WHERE (h.node, h.made, h.edits, h.caused, h.said, h.made_tx) IS DISTINCT FROM (r.node, r.made, r.edits, r.caused, r.said, r.made_tx)
     AND (public.core_now_filled() OR EXISTS (SELECT 1 FROM public.node_now w WHERE w.node = coalesce(r.node, h.node))
          OR NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = coalesce(r.node, h.node)))
$$;
CREATE FUNCTION core_node_hand_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_node_hand_diff() $$;
-- Both tables are written again from the history for the records that differ, and the rows of a record that is gone go; what people
-- set on a record stays.
CREATE FUNCTION core_node_now_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE ids uuid[]; c bigint;
BEGIN
  LOCK TABLE public.node IN SHARE ROW EXCLUSIVE MODE;   -- reads go on, writes wait
  LOCK TABLE public.fact IN SHARE ROW EXCLUSIVE MODE;
  ids := ARRAY(SELECT d.node FROM public.core_node_now_diff() d UNION SELECT d.node FROM public.core_node_hand_diff() d);
  DELETE FROM public.node_now w WHERE w.node = ANY (ids) AND NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = w.node);
  INSERT INTO public.node_now AS w (node, kind, state, state_at, first_by, edits, was_permission)
    SELECT r.* FROM public.core_node_now_rebuilt(ids) r
    ON CONFLICT (node) DO UPDATE SET kind = EXCLUDED.kind, state = EXCLUDED.state, state_at = EXCLUDED.state_at, first_by = EXCLUDED.first_by,
                                     edits = EXCLUDED.edits, was_permission = EXCLUDED.was_permission;
  DELETE FROM public.node_hand h WHERE h.node = ANY (ids);
  INSERT INTO public.node_hand SELECT r.* FROM public.core_node_hand_rebuilt(ids) r WHERE EXISTS (SELECT 1 FROM public.node x WHERE x.id = r.node);
  c := cardinality(ids);
  RETURN c;
END$$;
CREATE FUNCTION core_node_hand_repair() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_node_now_repair() $$;

-- ---- Who may call these
-- The application reads a record's present through core_now_of and changes it only through the four doors.
GRANT EXECUTE ON FUNCTION core_now_of(uuid[]), core_pin(uuid, boolean), core_checked(uuid), core_holds_until(uuid, timestamptz),
  core_replaced_by(uuid, uuid) TO core_app;

-- The drain that runs all the time goes on with the fill while it is on.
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
    PERFORM public.core_now_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    IF tm THEN
      PERFORM public.core_timing_add('core_search_drain.terms', mt);
      PERFORM public.core_timing_add('core_search_drain.insert', mi);
    END IF;
  END IF;
  RETURN QUERY SELECT ARRAY(SELECT DISTINCT u FROM unnest(got) u),
                      (SELECT count(*) FROM (SELECT 1 FROM public.search_pending LIMIT 10000) c),
                      (SELECT round(extract(epoch FROM now() - p.at)::numeric, 1) FROM public.search_pending p ORDER BY p.at LIMIT 1);
END$$;

