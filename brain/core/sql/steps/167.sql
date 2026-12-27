-- What         the log of ties: one row for each link added, removed or given another end time, and for each lapse the clock writes, with both
--              ends, who, when and the pair number of its two half-facts. A trigger on the halves writes it in their transaction; a fill
--              writes what older halves say, whole transactions at a time, beside the work. Pieces by month and a DEFAULT piece
-- Rows         none is written, changed or deleted: one new partitioned table with only its DEFAULT piece, and its fill table, empty.
--              The fill's first call makes the month pieces and places the fill. Nothing reads the rows while the setting link_log_reads
--              is not set, and nobody sets it here
-- Access       nobody sees or changes anything they could not before: the tables have no policy and no grant, the functions none either
--              but core_fills, which answers one yes or no a fill
-- Way back     the program of step 166, as it was: nothing it calls changed. The rows are made again from the halves at any time
-- from_sql: 72e0e6d7f5b6bdf3
-- compat_min: 56
-- locks_shared: fact
SET ROLE core_owner;

CREATE TABLE link_log (
  at     timestamptz NOT NULL,
  id     bigint NOT NULL,
  lid    bigint NOT NULL,                       -- the pair number both halves carry
  op     smallint NOT NULL CHECK (op IN (1, 2, 3)),   -- 1 added, 2 removed, 3 a new end time
  src    uuid,
  dst    uuid,
  kind   smallint NOT NULL,
  until  timestamptz,
  lapsed boolean NOT NULL,
  by     uuid NOT NULL,
  tx     xid8 NOT NULL,
  cause  jsonb,                                 -- what the halves carry when an automation wrote them
  everybody boolean NOT NULL DEFAULT false,     -- the clock let lapse a grant whose holder is everybody (the halves' "all")
  PRIMARY KEY (at, id)
) PARTITION BY RANGE (at);
CREATE INDEX link_log_src ON link_log (src, id);
CREATE INDEX link_log_dst ON link_log (dst, id);
CREATE INDEX link_log_tx ON link_log (tx, lid);
ALTER TABLE link_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE link_log FORCE ROW LEVEL SECURITY;
REVOKE ALL ON link_log FROM PUBLIC;
CREATE TABLE link_log_rest PARTITION OF link_log DEFAULT;

-- The pieces up to the end of next month; the first is everything before this month. A month that already has rows in the DEFAULT piece
-- keeps them there. Waits at most a second for its lock, and tries again at the next call. -> how many pieces it made
CREATE FUNCTION core_link_log_pieces() RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET lock_timeout = '1s' AS $$
DECLARE m timestamptz := date_trunc('month', now()); a timestamptz; b timestamptz; t text; n int := 0;
BEGIN
  FOR a, b, t IN VALUES ('-infinity'::timestamptz, m, 'link_log_before'),
                        (m, m + interval '1 month', 'link_log_' || to_char(m, 'YYYYMM')),
                        (m + interval '1 month', m + interval '2 months', 'link_log_' || to_char(m + interval '1 month', 'YYYYMM')) LOOP
    CONTINUE WHEN to_regclass('public.' || t) IS NOT NULL
               OR EXISTS (SELECT 1 FROM public.link_log_rest r WHERE r.at >= a AND r.at < b)
               OR (t = 'link_log_before' AND EXISTS (SELECT 1 FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
                                                      WHERE i.inhparent = 'public.link_log'::regclass AND c.relname LIKE 'link_log_2%'));
    BEGIN
      EXECUTE format('CREATE TABLE public.%I (LIKE public.link_log INCLUDING DEFAULTS INCLUDING CONSTRAINTS)', t);
      EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY, FORCE ROW LEVEL SECURITY', t);
      EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC', t);
      EXECUTE format('ALTER TABLE public.link_log ATTACH PARTITION public.%I FOR VALUES FROM (%s) TO (%L)', t,
                     CASE WHEN a = '-infinity' THEN 'MINVALUE' ELSE quote_literal(a) END, b);
      n := n + 1;
    EXCEPTION WHEN lock_not_available THEN NULL;
    END;
  END LOOP;
  RETURN n;
END$$;

-- ---- The writer: a trigger on the halves
-- The holder's half comes just before its node's half: it is noted for this transaction, and the node's half finds it by the note, which it
-- checks, so a setting written by anyone else pairs nothing. A node's half with no holder's half before it is a lapse of a grant to everybody.
CREATE FUNCTION fact_link_log() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE note text[] := string_to_array(nullif(current_setting('core.link_half', true), ''), ' '); s uuid;
BEGIN
  IF NEW.body->>'side' = 'src' THEN
    PERFORM set_config('core.link_half', NEW.node::text || ' ' || NEW.id::text, true);
    RETURN NULL;
  END IF;
  IF cardinality(note) = 2 AND pg_input_is_valid(note[1], 'uuid') AND pg_input_is_valid(note[2], 'bigint') THEN
    SELECT h.node INTO s FROM public.fact h WHERE h.node = note[1]::uuid AND h.id = note[2]::bigint
       AND h.tx = NEW.tx AND h.source = 'core' AND h.body->>'side' = 'src' AND h.body->'lid' = NEW.body->'lid';
  END IF;
  INSERT INTO public.link_log VALUES ((public.core_link_log_row(NEW, s, true)).*);
  RETURN NULL;
END$$;
CREATE TRIGGER fact_link_log AFTER INSERT ON fact FOR EACH ROW
  WHEN (NEW.source = 'core' AND NEW.body->>'op' IN ('link.add', 'link.remove', 'link.until')) EXECUTE FUNCTION fact_link_log();

-- The row one half stands for; other is the node of the other half, NULL when there is none. h_is_dst: the half is the node's.
CREATE OR REPLACE FUNCTION core_link_log_row(h public.fact, other uuid, h_is_dst boolean) RETURNS public.link_log LANGUAGE sql STABLE AS $$   -- no SET: inlined, as it is called for every half
  SELECT ROW(h.at, h.id, (h.body->>'lid')::bigint,
             CASE h.body->>'op' WHEN 'link.add' THEN 1 WHEN 'link.remove' THEN 2 ELSE 3 END,
             CASE WHEN h_is_dst THEN other ELSE h.node END, CASE WHEN h_is_dst THEN h.node ELSE other END,
             (h.body->>'kind')::smallint, (h.body->>'until')::timestamptz, coalesce((h.body->>'lapsed')::boolean, false),
             h.by, h.tx, h.body->'cause', coalesce((h.body->>'all')::boolean, false))::public.link_log
$$;

-- An erase takes the halves of what it erases: the rows keep only the ends whose half is left, and a row with neither goes.
CREATE FUNCTION fact_link_log_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE ns uuid[] := ARRAY(SELECT DISTINCT g.node FROM gone g WHERE g.source = 'core' AND g.body->>'op' LIKE 'link.%');
BEGIN
  IF cardinality(ns) = 0 THEN RETURN NULL; END IF;
  UPDATE public.link_log SET src = NULL WHERE src = ANY (ns);
  UPDATE public.link_log SET dst = NULL WHERE dst = ANY (ns);
  DELETE FROM public.link_log WHERE src IS NULL AND dst IS NULL;
  RETURN NULL;
END$$;
CREATE TRIGGER fact_link_log_gone AFTER DELETE ON fact REFERENCING OLD TABLE AS gone FOR EACH STATEMENT EXECUTE FUNCTION fact_link_log_gone();

-- ---- The readers, each asking the setting
CREATE FUNCTION core_link_log_reads() RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT s.value FROM public.core_setting s WHERE s.key = 'link_log_reads') = 'true'::jsonb, false) $$;

-- The switch, the database owner's alone (no grant): on only once the fill has ended and the halves and the rows agree; off at any time,
-- and then every reader reads the halves again at its next statement.
CREATE FUNCTION core_link_log_switch(reads boolean) RETURNS boolean LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT reads THEN DELETE FROM public.core_setting WHERE key = 'link_log_reads'; RETURN false; END IF;
  IF NOT public.core_link_log_filled() OR public.core_link_log_check() <> 0 THEN
    RAISE EXCEPTION 'the log of ties is read only once its fill has ended and its check is zero' USING ERRCODE = '55000';
  END IF;
  INSERT INTO public.core_setting (key, value) VALUES ('link_log_reads', 'true') ON CONFLICT (key) DO UPDATE SET value = 'true';
  RETURN true;
END$$;

-- The history of node x's ties as its halves tell it: newest first, below `before`, at most lim, to a caller who may change x, as the core's
-- records on a node are shown (reading/one-record.sql). The other end is never named.
CREATE OR REPLACE FUNCTION core_link_history(x uuid, before bigint, lim int) RETURNS TABLE (id bigint, body jsonb, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  IF x IS NULL OR lim IS NULL OR lim < 1 OR NOT coalesce((SELECT a.chg FROM public.core_access(ARRAY[x]) a), false) THEN RETURN; END IF;
  IF NOT public.core_link_log_reads() THEN
    RETURN QUERY SELECT f.id, f.body, f.by, f.at FROM public.fact f
      WHERE f.node = x AND f.source = 'core' AND f.body->>'op' IN ('link.add', 'link.remove', 'link.until') AND (before IS NULL OR f.id < before)
      ORDER BY f.id DESC LIMIT lim;
    RETURN;
  END IF;
  RETURN QUERY
    SELECT l.id, jsonb_build_object('op', (ARRAY['link.add', 'link.remove', 'link.until'])[l.op], 'lid', l.lid, 'kind', l.kind, 'side', l.side)
                 || CASE WHEN l.until IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('until', l.until) END
                 || CASE WHEN l.lapsed THEN '{"lapsed": true}'::jsonb ELSE '{}'::jsonb END
                 || CASE WHEN l.everybody THEN '{"all": true}'::jsonb ELSE '{}'::jsonb END
                 || CASE WHEN l.cause IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('cause', l.cause) END, l.by, l.at
      FROM ((SELECT r.*, 'src' AS side FROM public.link_log r WHERE r.src = x AND (before IS NULL OR r.id < before) ORDER BY r.id DESC LIMIT lim)
            UNION ALL
            (SELECT r.*, 'dst' FROM public.link_log r WHERE r.dst = x AND (before IS NULL OR r.id < before) ORDER BY r.id DESC LIMIT lim)) l
     ORDER BY l.id DESC, l.side LIMIT lim;
END$$;

-- Rights somebody gave until a time, which their holder, or a member of a holder that is a group, then moved to a later time or to none, with
-- that given time (access/lost-rights.sql). From the rows when the setting is on: each act is one row, so no halves are paired.
CREATE FUNCTION core_link_log_moved() RETURNS TABLE (src uuid, dst uuid, kind smallint, given timestamptz) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT * FROM public.core_lapse_moved() WHERE NOT public.core_link_log_reads()
  UNION ALL
  SELECT m.src, m.dst, m.kind, min(g.until) FROM (
      SELECT DISTINCT l.src, l.dst, l.kind, l.until, u.by AS mover FROM public.link_log u
        JOIN public.link l ON l.src = u.src AND l.dst = u.dst AND l.kind = u.kind AND l.by <> u.by
       WHERE u.op = 3 AND u.kind IN (2, 3)
         AND (u.by = u.src OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = u.by AND c.kind = 1 AND c.anc = u.src))) m
   CROSS JOIN LATERAL (
      SELECT d.until FROM public.link_log d
       WHERE d.src = m.src AND d.dst = m.dst AND d.kind = m.kind AND d.kind IN (2, 3)
         AND (d.op = 1 OR (d.op = 3 AND d.by IS DISTINCT FROM public.core_worker())) AND d.by <> m.mover
       ORDER BY d.id DESC LIMIT 1) g
   WHERE public.core_link_log_reads() AND g.until IS NOT NULL AND (m.until IS NULL OR m.until > g.until)
     AND NOT public.core_changes_apart(m.mover, m.src, m.kind, m.dst)
   GROUP BY m.src, m.dst, m.kind
$$;

-- ---- The fill, for a database with halves older than the rows
-- Whole transactions in the order of their numbers, below the first transaction that was still open at its first call (every one after the
-- step has its rows from the trigger). A pair that already has its row is passed, so a fill that meets the writer writes no second row.
-- Its one row says where it stands; the first call makes it. A new database is filled from the start.
CREATE TABLE link_log_fill (
  name    text PRIMARY KEY,
  tx      xid8,                           -- the last transaction read
  upto    xid8 NOT NULL,                  -- read below this one
  done    boolean NOT NULL DEFAULT false,
  stopped boolean NOT NULL DEFAULT false  -- set by whoever runs the database: the fill waits until it is unset
);
ALTER TABLE link_log_fill ENABLE ROW LEVEL SECURITY;
ALTER TABLE link_log_fill FORCE ROW LEVEL SECURITY;
REVOKE ALL ON link_log_fill FROM PUBLIC;

CREATE FUNCTION core_link_log_filled() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.link_log_fill f WHERE f.name = 'link_log' AND f.done) $$;

-- The rows a set of halves stands for: each pair once, by its transaction and pair number; a half alone keeps only its own end.
CREATE FUNCTION core_link_log_of(halves public.fact[]) RETURNS SETOF public.link_log LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp SET enable_nestloop = off AS $$
  WITH h AS MATERIALIZED (SELECT * FROM unnest(halves) h WHERE h.source = 'core' AND h.body->>'op' IN ('link.add', 'link.remove', 'link.until')),
       d AS MATERIALIZED (SELECT * FROM h WHERE h.body->>'side' = 'dst'),
       s AS MATERIALIZED (SELECT * FROM h WHERE h.body->>'side' = 'src')
  SELECT (public.core_link_log_row(d::public.fact, s.node, true)).* FROM d LEFT JOIN s ON s.tx = d.tx AND s.body->'lid' = d.body->'lid'
  UNION ALL
  SELECT (public.core_link_log_row(s::public.fact, NULL, false)).* FROM s
   WHERE NOT EXISTS (SELECT 1 FROM d WHERE d.tx = s.tx AND d.body->'lid' = s.body->'lid')
$$;

-- About lim facts a call, whole transactions. -> how many facts it read; 0 once done or stopped
CREATE OR REPLACE FUNCTION core_link_log_fill_more(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE p public.link_log_fill; last xid8; fs public.fact[];
BEGIN
  IF NOT public.core_fill_may() THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  PERFORM public.core_link_log_pieces();
  INSERT INTO public.link_log_fill (name, upto) VALUES ('link_log', pg_snapshot_xmin(pg_current_snapshot())) ON CONFLICT (name) DO NOTHING;
  SELECT * INTO p FROM public.link_log_fill WHERE name = 'link_log' AND NOT done AND NOT stopped FOR UPDATE SKIP LOCKED;
  IF NOT FOUND THEN RETURN 0; END IF;
  SELECT f.tx INTO last FROM public.fact f WHERE (p.tx IS NULL OR f.tx > p.tx) AND f.tx < p.upto
   ORDER BY f.tx, f.id OFFSET greatest(coalesce(lim, 5000), 1) - 1 LIMIT 1;
  fs := ARRAY(SELECT f FROM public.fact f WHERE (p.tx IS NULL OR f.tx > p.tx) AND f.tx < p.upto AND (last IS NULL OR f.tx <= last));
  INSERT INTO public.link_log SELECT r.* FROM public.core_link_log_of(fs) r
   WHERE NOT EXISTS (SELECT 1 FROM public.link_log x WHERE x.tx = r.tx AND x.lid = r.lid);
  UPDATE public.link_log_fill SET tx = coalesce(last, p.tx), done = last IS NULL WHERE name = 'link_log';
  RETURN cardinality(fs);
END$$;

-- ---- Made again from the halves, compared, checked, repaired
CREATE FUNCTION core_link_log_rebuilt() RETURNS SETOF public.link_log LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT * FROM public.core_link_log_of(ARRAY(SELECT f FROM public.fact f
                                                WHERE f.source = 'core' AND f.body->>'op' IN ('link.add', 'link.remove', 'link.until')))
$$;

-- Compared without the row's id: a row whose node-side half went with an erase keeps the number it was written with.
CREATE OR REPLACE FUNCTION core_link_log_diff() RETURNS TABLE (key text, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH r AS MATERIALIZED (SELECT at, lid, op, src, dst, kind, until, lapsed, by, tx, cause, everybody FROM public.core_link_log_rebuilt()),
       s AS MATERIALIZED (SELECT at, lid, op, src, dst, kind, until, lapsed, by, tx, cause, everybody FROM public.link_log)
  SELECT concat_ws(' ', x.tx, x.lid), 'extra' FROM (SELECT * FROM s EXCEPT SELECT * FROM r) x
  UNION ALL SELECT concat_ws(' ', y.tx, y.lid), 'missing' FROM (SELECT * FROM r EXCEPT SELECT * FROM s) y
$$;

-- A row the fill has not made yet is no fault.
CREATE FUNCTION core_link_log_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_link_log_diff() d WHERE d.what <> 'missing' OR public.core_link_log_filled() $$;

CREATE FUNCTION core_link_log_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  LOCK TABLE public.fact IN SHARE MODE;                -- reads go on, writes wait
  SELECT count(*) INTO c FROM public.core_link_log_diff();
  DELETE FROM public.link_log; INSERT INTO public.link_log SELECT * FROM public.core_link_log_rebuilt();
  RETURN c;
END$$;

-- The class of every table, the new ones with theirs.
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
  ('core_erasing', 'work', 'with its transaction'),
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
  ('life_delta', 'work', 'after a term'),       -- ends with the next drain; holds a record's id and nothing else of it
  ('change_in', 'work', 'after a term'),       -- taken by the sequencer
  ('change', 'made', 'after a term'),          -- a day's piece goes once every reader is past it
  ('change_default', 'made', 'after a term'),  -- stays empty while the pieces are made ahead
  ('change_top', 'now', 'never'),              -- the last position given
  ('event_in', 'made', 'after a term'),        -- let go after events_keep_days
  ('queue_item', 'made', 'made again'),        -- made from the queue's facts
  ('receipt', 'work', 'after a term'),         -- let go after answers_keep_days; an erase takes the answers of the record
  ('receipt_fill', 'now', 'never'),            -- the place of a fill; it holds no record
  ('sight_mark', 'made', 'made again'),        -- an erase makes a record's rows again from the facts it leaves
  ('right_end', 'made', 'made again'),         -- an erase makes a record's rows again from the facts it leaves
  ('clock_place', 'now', 'never'),             -- where the lapse clock stands; it holds no record
  ('rights_fill', 'now', 'never'),             -- the place of a fill; it holds no record
  ('rights_fill_half', 'made', 'made again'),  -- halves read from the facts that wait for their pair, taken once paired
  ('rights_check', 'now', 'never'),            -- the cursor of the compare; it holds no record
  ('link_log', 'made', 'made again'),          -- an erase takes the ends of what it erases; a row with neither goes
  ('link_log_rest', 'made', 'made again'),     -- the piece of link_log for rows no month's piece takes
  ('link_log_fill', 'now', 'never')            -- the place of a fill; it holds no record
  ) t(name, class, ends) $$;

-- The drain also runs the fill of this log, so it rests as the drain does.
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

-- A fill of the new tables answers "held" while the switch fills_on is off (records/fill-may.sql), whatever it has done.
CREATE FUNCTION core_fill_shown(done boolean) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN public.core_fills_on() THEN to_jsonb(done) ELSE '"held"'::jsonb END $$;

-- Whether each fill has ended, in one call, for /readyz.
CREATE OR REPLACE FUNCTION core_fills() RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT jsonb_build_object(
    'heads', public.core_heads_filled(),
    'lists', CASE WHEN public.core_lists_fill_on() THEN to_jsonb(public.core_sort_key_begun()   -- not held by fills_on: the lists' fill
                     AND NOT EXISTS (SELECT 1 FROM public.sort_key_fill f WHERE NOT f.done)) ELSE '"stopped"'::jsonb END,
    'consent', public.core_consents_filled(),
    'names', public.core_fill_shown(public.core_names_filled()),
    'earlier_texts', public.core_fill_shown(EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'node_rev_filled')),
    'record_state', public.core_fill_shown(public.core_now_filled()),
    'stream', public.core_fill_shown(coalesce((SELECT (s.value->>'done')::boolean FROM public.core_setting s WHERE s.key = 'change_fill'), false)),
    'events', public.core_fill_shown(EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'events_fill' AND s.value->>'done' = 'true')),
    'kind_counts', public.core_fill_shown(public.core_life_filled()),
    'answers', public.core_fill_shown(EXISTS (SELECT 1 FROM public.receipt_fill f WHERE f.done)),
    'search', public.core_fill_shown(EXISTS (SELECT 1 FROM public.search_doc_fill f WHERE f.done)),
    'last_use', public.core_fill_shown(public.core_used_filled()),
    'rights', public.core_fill_shown(public.core_rights_filled()),
    'ties', public.core_fill_shown(public.core_link_log_filled()))
$$;
GRANT EXECUTE ON FUNCTION core_fills() TO core_app;
