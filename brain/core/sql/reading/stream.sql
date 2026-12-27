-- The change stream as a table of its own: every fact gets a position, given in the order the facts committed.
--
-- Every writer puts its facts' ids in change_in, in its own transaction (a statement trigger). One sequencer at a time moves the committed
-- ones into change, each with the next number of change_pos. A row of a transaction that is still open is not visible to the sequencer and
-- waits for a later pass, so it delays only itself: nobody else's rows wait for it. A pass ends (it commits) before the next can start, so a
-- later pass always gives higher numbers: reading "pos > the last one read" loses nothing and repeats nothing. The position is ordinary data,
-- so a copy restored onto another server goes on where it stood, which a transaction number does not.
--
-- For now the old stream (reading/changes.sql) is what every reader reads. This one is written beside it and compared with it
-- (core_change_diff): nothing reads it to decide anything yet.
--
-- The rows hold ids only. No policy and no grant: only the functions here read them. A fact that is deleted takes its row with it, in the
-- same statement, so an erase leaves nothing of the erased here. change is cut into one piece a day, and a piece goes whole
-- (core_change_upkeep), once it is older than change_keep_days, a core setting (unset: every piece is kept), and no reader's place is
-- still inside it.
SET ROLE core_owner;

CREATE SEQUENCE change_pos;
CREATE TABLE change_in (
  id   bigint PRIMARY KEY,                    -- the fact's id
  node uuid   NOT NULL,
  tx   xid8   NOT NULL,                       -- the writer's transaction: kept as information, never a cursor
  at   timestamptz NOT NULL DEFAULT now()
) WITH (fillfactor = 100, autovacuum_vacuum_scale_factor = 0, autovacuum_vacuum_threshold = 2000);
CREATE TABLE change (
  pos  bigint NOT NULL,
  id   bigint NOT NULL,
  node uuid   NOT NULL,
  tx   xid8   NOT NULL,
  day  date   NOT NULL DEFAULT (now() AT TIME ZONE 'UTC')::date
) PARTITION BY RANGE (day);
CREATE TABLE change_default PARTITION OF change DEFAULT;   -- stays empty while upkeep makes the pieces ahead; the check says so
CREATE INDEX change_by_pos ON change (pos);
CREATE INDEX change_by_node ON change (node, id);
CREATE TABLE change_top (one boolean PRIMARY KEY DEFAULT true CHECK (one), pos bigint NOT NULL, at timestamptz NOT NULL);
REVOKE ALL ON change_in, change, change_default, change_top FROM PUBLIC;
ALTER TABLE change_in ENABLE ROW LEVEL SECURITY;  ALTER TABLE change_in FORCE ROW LEVEL SECURITY;
ALTER TABLE change ENABLE ROW LEVEL SECURITY;     ALTER TABLE change FORCE ROW LEVEL SECURITY;
ALTER TABLE change_top ENABLE ROW LEVEL SECURITY; ALTER TABLE change_top FORCE ROW LEVEL SECURITY;

-- Where the stream begins. A fact written before it has no row until the fill reaches it; the fill gives it a position below zero, in id
-- order, so the past lies below everything the sequencer gives. The fill keeps one row, change_fill in core_setting, which it makes at its
-- first call: since (the oldest time it brings), below (how far down it has come), and done or stopped.
CREATE FUNCTION core_change_past(id bigint) RETURNS bigint LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT id - 4611686018427387904 $$;     -- 2^62: every fact id lies below it

-- ---- Writers
CREATE FUNCTION change_in_fact() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.change_in (id, node, tx) SELECT n.id, n.node, n.tx FROM new_facts n;
  RETURN NULL;
END$$;
CREATE TRIGGER change_in_fact AFTER INSERT ON fact REFERENCING NEW TABLE AS new_facts FOR EACH STATEMENT EXECUTE FUNCTION change_in_fact();

CREATE FUNCTION change_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.change_in i USING old_facts o WHERE i.id = o.id;
  DELETE FROM public.change c USING old_facts o WHERE c.node = o.node AND c.id = o.id;
  RETURN NULL;
END$$;
CREATE TRIGGER change_gone AFTER DELETE ON fact REFERENCING OLD TABLE AS old_facts FOR EACH STATEMENT EXECUTE FUNCTION change_gone();

-- ---- The sequencer
-- At most lim committed rows of change_in, oldest id first, get their positions. -1: another pass runs now, and takes them. With nothing to do
-- it reads the root page of change_in's key and nothing else. The first pass of a day in a session makes that day's piece first, so a brain
-- that stood still for days, or a restored copy, never writes into the default piece.
CREATE FUNCTION core_change_seq(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET enable_seqscan = off SET lock_timeout = '1s' AS $$
DECLARE n int; today date := (now() AT TIME ZONE 'UTC')::date;
BEGIN
  IF NOT pg_try_advisory_xact_lock(7120) THEN RETURN -1; END IF;
  IF coalesce(current_setting('core.change_day', true), '') <> today::text THEN
    PERFORM public.core_change_piece(today);
    PERFORM set_config('core.change_day', today::text, false);
  END IF;
  WITH t AS (DELETE FROM public.change_in i WHERE i.id IN (SELECT x.id FROM public.change_in x ORDER BY x.id
                                                            LIMIT greatest(least(coalesce(lim, 1000), 10000), 1) FOR UPDATE SKIP LOCKED)
              RETURNING i.id, i.node, i.tx),
       m AS (INSERT INTO public.change (pos, id, node, tx, day) SELECT nextval('public.change_pos'), o.id, o.node, o.tx, today
               FROM (SELECT * FROM t ORDER BY t.id) o RETURNING 1)
  SELECT count(*) INTO n FROM m;
  IF n > 0 THEN
    INSERT INTO public.change_top (pos, at) VALUES (currval('public.change_pos'), now())
      ON CONFLICT (one) DO UPDATE SET pos = EXCLUDED.pos, at = EXCLUDED.at;
  END IF;
  RETURN n;
END$$;

-- The highest position given, 0 before the first: one page.
CREATE FUNCTION core_change_mark() RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT t.pos FROM public.change_top t), 0) $$;

-- ---- Pieces, the term, and the fill
-- The piece of day d, made when it is missing. Rows of that day that already lie in the default piece move into it.
CREATE FUNCTION core_change_piece(d date) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE name text := 'change_' || to_char(d, 'YYYYMMDD');
BEGIN
  IF to_regclass('public.' || name) IS NOT NULL THEN RETURN; END IF;
  CREATE TEMP TABLE change_moved ON COMMIT DROP AS
    WITH m AS (DELETE FROM public.change_default c WHERE c.day = d RETURNING c.pos, c.id, c.node, c.tx, c.day) SELECT * FROM m;
  EXECUTE format('CREATE TABLE public.%I PARTITION OF public.change FOR VALUES FROM (%L) TO (%L)', name, d, d + 1);
  EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY, FORCE ROW LEVEL SECURITY', name);
  INSERT INTO public.change (pos, id, node, tx, day) SELECT m.pos, m.id, m.node, m.tx, m.day FROM pg_temp.change_moved m;
  DROP TABLE pg_temp.change_moved;
END$$;
SELECT core_change_piece((now() AT TIME ZONE 'UTC')::date + g) FROM generate_series(-2, 2) g;

-- The lowest position a reader's place still stands at: the worker keeps its place in run_kept (work/runs.sql). Positions, never transaction
-- numbers: after a restore onto another server new transactions may number below old places. NULL when no place is known, or one has no
-- position yet: then nothing may go.
CREATE FUNCTION core_change_held() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN bool_and(k.body->>'pos' ~ '^-?[0-9]{1,19}$') THEN min((k.body->>'pos')::bigint) END
    FROM public.run_kept k WHERE k.slot = 'stream_place' $$;

-- The fill's row, made at its first call: the facts of the last two days, from the newest transaction down. NULL while it has none.
CREATE FUNCTION core_change_fill() RETURNS jsonb LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.value FROM public.core_setting s WHERE s.key = 'change_fill' $$;

-- One batch of the fill: the next transactions below its place, about lim facts, each taken whole, the ones the stream does not hold yet. When
-- it meets a fact older than since, it is done. It holds the lock every writer of fact holds, which the erase's lock waits for and which waits
-- for the erase: so a fact being erased is either read after the erase, and is gone, or its row is written before, and the erase takes it.
CREATE FUNCTION core_change_fill_more(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE f jsonb; c xid8; since timestamptz; low xid8; old xid8; n int := 0;
BEGIN
  IF NOT public.core_fill_may() THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  INSERT INTO public.core_setting (key, value)
    SELECT 'change_fill', jsonb_build_object('since', now() - interval '2 days', 'done', false, 'stopped', false,
                                             'below', coalesce((SELECT (t.tx::text::numeric + 1)::text FROM public.fact t ORDER BY t.tx DESC LIMIT 1), pg_current_xact_id()::text))
    ON CONFLICT (key) DO NOTHING;
  SELECT s.value INTO f FROM public.core_setting s WHERE s.key = 'change_fill' FOR UPDATE SKIP LOCKED;
  IF f IS NULL OR (f->>'done')::boolean OR (f->>'stopped')::boolean THEN RETURN 0; END IF;
  LOCK TABLE public.fact IN ROW EXCLUSIVE MODE;
  since := (f->>'since')::timestamptz; c := (f->>'below')::xid8;
  SELECT min(x.tx) INTO low FROM (SELECT t.tx FROM public.fact t WHERE t.tx < c ORDER BY t.tx DESC LIMIT greatest(lim, 1)) x;
  IF low IS NOT NULL THEN
    WITH w AS (SELECT t.id, t.node, t.tx, t.at FROM public.fact t WHERE t.tx >= low AND t.tx < c),
         o AS (SELECT max(w.tx) AS tx FROM w WHERE w.at < since),
         ins AS (INSERT INTO public.change (pos, id, node, tx, day)
                   SELECT public.core_change_past(w.id), w.id, w.node, w.tx, greatest((w.at AT TIME ZONE 'UTC')::date, (since AT TIME ZONE 'UTC')::date)
                     FROM w
                    WHERE w.tx > coalesce((SELECT o.tx FROM o), '0'::xid8)
                      AND NOT EXISTS (SELECT 1 FROM public.change_in i WHERE i.id = w.id)
                      AND NOT EXISTS (SELECT 1 FROM public.change k WHERE k.node = w.node AND k.id = w.id)
                   RETURNING 1)
    SELECT (SELECT count(*) FROM ins), (SELECT o.tx FROM o) INTO n, old;
    IF old IS NOT NULL THEN low := (old::text::numeric + 1)::text::xid8; END IF;
  END IF;
  UPDATE public.core_setting SET value = value || jsonb_build_object('below', coalesce(low, c)::text, 'done', low IS NULL OR old IS NOT NULL)
   WHERE key = 'change_fill';
  RETURN n;
END$$;
-- Whoever runs the database may stop the fill; the facts it brought stay.
CREATE FUNCTION core_change_fill_stop() RETURNS void LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  UPDATE public.core_setting SET value = value || '{"stopped": true}' WHERE key = 'change_fill' $$;

-- Upkeep, from the brain's leader about once a minute: the pieces for today and the two days after, a batch of the fill while it is on, one
-- window of the comparison, and the pieces past the term. A piece goes only when it is older than change_keep_days and its highest position
-- lies below the place of every reader, so no reader loses a row it has not passed. With the term unset nothing goes.
CREATE FUNCTION core_change_upkeep(lim int) RETURNS TABLE (filled int, dropped int) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET lock_timeout = '1s' AS $$
DECLARE keep jsonb; p record; held bigint; hi bigint; today date := (now() AT TIME ZONE 'UTC')::date;
BEGIN
  lim := least(greatest(coalesce(lim, 1000), 1), 10000);
  PERFORM public.core_change_piece(today + g) FROM generate_series(0, 2) g;
  filled := public.core_change_fill_more(lim); dropped := 0;
  PERFORM public.core_change_compare(200);            -- about 4 pages a fact: a window a minute is enough
  SELECT s.value INTO keep FROM public.core_setting s WHERE s.key = 'change_keep_days';
  held := public.core_change_held();
  IF keep IS NULL OR jsonb_typeof(keep) <> 'number' OR held IS NULL THEN RETURN NEXT; RETURN; END IF;
  FOR p IN SELECT c.relname FROM pg_inherits h JOIN pg_class c ON c.oid = h.inhrelid
            WHERE h.inhparent = 'public.change'::regclass AND c.relname ~ '^change_[0-9]{8}$'
              AND to_date(right(c.relname, 8), 'YYYYMMDD') < today - (keep #>> '{}')::int ORDER BY 1 LOOP
    EXECUTE format('SELECT max(pos) FROM public.%I', p.relname) INTO hi;
    EXIT WHEN hi IS NOT NULL AND hi >= held;       -- a reader is still inside it: it and every later piece stay
    EXECUTE format('DROP TABLE public.%I', p.relname);
    dropped := dropped + 1;
  END LOOP;
  RETURN NEXT;
END$$;

-- ---- The four functions of a made table, and the comparison with the old stream
-- The stream is compared a window at a time. A window is the old stream's window of transactions [lo, hi), read by fact_tx as the old stream
-- reads it, and a window of positions (p, q]. What the stream must hold for the first: every fact of it, in change or still in change_in.
CREATE FUNCTION core_change_rebuilt(lo xid8, hi xid8) RETURNS TABLE (id bigint, node uuid, tx xid8) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.id, f.node, f.tx FROM public.fact f WHERE f.tx >= lo AND f.tx < hi $$;
CREATE FUNCTION core_change_diff(lo xid8, hi xid8, p bigint, q bigint) RETURNS TABLE (id bigint, node uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT r.id, r.node, CASE WHEN k.id IS NULL THEN 'missing' ELSE 'differs' END
    FROM public.core_change_rebuilt(lo, hi) r
    LEFT JOIN LATERAL (SELECT c.id, c.tx FROM public.change c WHERE c.node = r.node AND c.id = r.id
                       UNION ALL SELECT i.id, i.tx FROM public.change_in i WHERE i.id = r.id) k ON true
   WHERE k.id IS NULL OR k.tx <> r.tx
  UNION ALL
  SELECT c.id, c.node, CASE WHEN f.id IS NULL THEN 'no such fact' WHEN f.tx <> c.tx THEN 'differs' ELSE 'twice' END
    FROM public.change c LEFT JOIN public.fact f ON f.node = c.node AND f.id = c.id
   WHERE c.pos > p AND c.pos <= q
     AND (f.id IS NULL OR f.tx <> c.tx
          OR EXISTS (SELECT 1 FROM public.change d WHERE d.node = c.node AND d.id = c.id AND d.pos <> c.pos)
          OR EXISTS (SELECT 1 FROM public.change_in i WHERE i.id = c.id))
$$;
-- One window after the last, of about lim facts and lim positions, ended below every open transaction; the outcome and its time are kept in
-- the row change_compare. Transaction numbers lower than the last window's mean a copy restored onto another server: the window starts again
-- from now, and the row says so. A window with faults stays the window until it is put right (core_change_repair). Run by the leader's upkeep.
CREATE FUNCTION core_change_compare(lim int) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r jsonb; x xid8 := pg_snapshot_xmin(pg_current_snapshot()); lo xid8; hi xid8; p bigint; q bigint; n bigint; again boolean := false;
BEGIN
  INSERT INTO public.core_setting (key, value) VALUES ('change_compare', jsonb_build_object('tx', x::text, 'pos', public.core_change_mark(),
         'faults', 0, 'at', now(), 'clean_since', now(), 'restarted', false)) ON CONFLICT (key) DO NOTHING;
  SELECT s.value INTO r FROM public.core_setting s WHERE s.key = 'change_compare' FOR UPDATE SKIP LOCKED;
  IF r IS NULL THEN RETURN NULL; END IF;
  IF (r->>'faults')::bigint > 0 THEN            -- a window with faults is looked at again until it is put right
    lo := (r#>>'{window,0}')::xid8; hi := (r#>>'{window,1}')::xid8; p := (r#>>'{window,2}')::bigint; q := (r#>>'{window,3}')::bigint;
    n := (SELECT count(*) FROM public.core_change_diff(lo, hi, p, q));
    r := r || jsonb_build_object('faults', n, 'at', now(), 'clean_since', CASE WHEN n = 0 THEN to_jsonb(now()) END);
    UPDATE public.core_setting SET value = r WHERE key = 'change_compare';
    RETURN r;
  END IF;
  lo := (r->>'tx')::xid8;
  IF lo > x THEN lo := x; again := true; END IF;
  hi := coalesce((SELECT t.tx FROM public.fact t WHERE t.tx >= lo AND t.tx < x ORDER BY t.tx OFFSET greatest(lim, 1) LIMIT 1), x);
  IF hi = lo THEN hi := coalesce((SELECT min(t.tx) FROM public.fact t WHERE t.tx > lo AND t.tx < x), x); END IF;   -- one large transaction, whole
  p := (r->>'pos')::bigint;
  q := coalesce((SELECT max(z.pos) FROM (SELECT c.pos FROM public.change c WHERE c.pos > p ORDER BY c.pos LIMIT greatest(lim, 1)) z), p);
  n := (SELECT count(*) FROM public.core_change_diff(lo, hi, p, q));
  r := jsonb_build_object('tx', hi::text, 'pos', q, 'faults', n, 'at', now(), 'window', jsonb_build_array(lo::text, hi::text, p, q),
                          'clean_since', CASE WHEN n = 0 THEN coalesce(r->'clean_since', to_jsonb(now())) END, 'restarted', again);
  UPDATE public.core_setting SET value = r WHERE key = 'change_compare';
  RETURN r;
END$$;
-- A fault: the last window's faults, the comparison not run for ten minutes since it began, a row in the default piece, or a row that waits
-- in change_in longer than a minute (nobody sequences).
CREATE FUNCTION core_change_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT (s.value->>'faults')::bigint + CASE WHEN (s.value->>'at')::timestamptz < now() - interval '10 minutes' THEN 1 ELSE 0 END
                     FROM public.core_setting s WHERE s.key = 'change_compare'), 0)
       + (SELECT count(*) FROM (SELECT 1 FROM public.change_default LIMIT 1000) d)
       + (SELECT count(*) FROM (SELECT 1 FROM public.change_in i WHERE i.at < now() - interval '1 minute' LIMIT 1) x) $$;
-- Puts one window right: a row that is not its fact's goes, a fact that has no row gets one through change_in, as a writer would give it.
CREATE FUNCTION core_change_repair(lo xid8, hi xid8, p bigint, q bigint) RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c bigint;
BEGIN
  LOCK TABLE public.fact IN SHARE ROW EXCLUSIVE MODE;   -- reads go on, writes wait
  PERFORM pg_advisory_xact_lock(7120);                  -- and no pass runs
  CREATE TEMP TABLE core_change_rb ON COMMIT DROP AS SELECT DISTINCT d.id, d.node FROM public.core_change_diff(lo, hi, p, q) d;
  DELETE FROM public.change k USING pg_temp.core_change_rb d WHERE k.node = d.node AND k.id = d.id;
  DELETE FROM public.change_in k USING pg_temp.core_change_rb d WHERE k.id = d.id;
  INSERT INTO public.change_in (id, node, tx) SELECT f.id, f.node, f.tx FROM pg_temp.core_change_rb d JOIN public.fact f ON f.node = d.node AND f.id = d.id;
  SELECT count(*) INTO c FROM pg_temp.core_change_rb;
  DROP TABLE pg_temp.core_change_rb;
  RETURN c;
END$$;

-- ---- Who may call these: the leader's sequencer and upkeep. They answer counts only.
GRANT EXECUTE ON FUNCTION core_change_seq(int), core_change_upkeep(int) TO core_app;
