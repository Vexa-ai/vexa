-- The change stream: every fact gets a position, in the order the facts committed, and a reader's place is the last position it read.
--
-- Every writer puts its facts' ids in change_in, in its own transaction (a statement trigger). One sequencer at a time moves at most lim
-- committed rows of it into change, each with the next number of change_pos. A row of a transaction that is still open is not visible to
-- the sequencer and waits for a later pass, so it delays only itself. A pass commits before the next can start, so a later pass always
-- gives higher numbers: reading "pos > the last one read" loses nothing and repeats nothing, and a page of lim positions holds at most lim
-- facts, also when one transaction wrote half a million.
--
-- The rows hold ids only: no policy and no grant; only the functions here and in stream-read.sql read them. A fact that is deleted takes
-- its row with it, in the same statement, so an erase leaves nothing of the erased here. change is cut into one piece a day, and a piece
-- goes whole once it is older than change_keep_days (operating/settings.sql) and no reader's place is still inside it.
--
-- Positions are data: they are carried and copied with the facts, so a worker on a carried base, or on a copy brought back elsewhere, goes
-- on from its own place, and nothing is skipped or done twice.
SET ROLE core_owner;

CREATE SEQUENCE change_pos;
CREATE TABLE change_in (
  id   bigint PRIMARY KEY,                    -- the fact's id
  node uuid   NOT NULL,
  at   timestamptz NOT NULL DEFAULT now()
) WITH (fillfactor = 100, autovacuum_vacuum_scale_factor = 0, autovacuum_vacuum_threshold = 2000);
CREATE TABLE change (
  pos  bigint NOT NULL,
  id   bigint NOT NULL,
  node uuid   NOT NULL,
  day  date   NOT NULL DEFAULT (now() AT TIME ZONE 'UTC')::date
) PARTITION BY RANGE (day);
CREATE TABLE change_default PARTITION OF change DEFAULT;   -- stays empty while upkeep makes the pieces ahead; the check counts its rows
CREATE INDEX change_by_pos ON change (pos);
CREATE INDEX change_by_node ON change (node, pos);
CREATE TABLE change_top (
  one    boolean PRIMARY KEY DEFAULT true CHECK (one),
  pos    bigint NOT NULL DEFAULT 0,            -- the highest position given
  at     timestamptz NOT NULL DEFAULT now()
);
INSERT INTO change_top DEFAULT VALUES;
REVOKE ALL ON change_in, change, change_default, change_top FROM PUBLIC;
ALTER TABLE change_in ENABLE ROW LEVEL SECURITY;  ALTER TABLE change_in FORCE ROW LEVEL SECURITY;
ALTER TABLE change ENABLE ROW LEVEL SECURITY;     ALTER TABLE change FORCE ROW LEVEL SECURITY;
ALTER TABLE change_top ENABLE ROW LEVEL SECURITY; ALTER TABLE change_top FORCE ROW LEVEL SECURITY;

-- ---- Writers
CREATE FUNCTION change_in_fact() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.change_in (id, node) SELECT n.id, n.node FROM new_facts n;
  RETURN NULL;
END$$;
CREATE TRIGGER change_in_fact AFTER INSERT ON fact REFERENCING NEW TABLE AS new_facts FOR EACH STATEMENT EXECUTE FUNCTION change_in_fact();

CREATE FUNCTION change_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.change_in i USING old_facts o WHERE i.id = o.id;
  -- the rows of the nodes concerned, by change_by_node, and among them the facts gone
  DELETE FROM public.change c WHERE c.node IN (SELECT DISTINCT o.node FROM old_facts o) AND (c.node, c.id) IN (SELECT o.node, o.id FROM old_facts o);
  RETURN NULL;
END$$;
CREATE TRIGGER change_gone AFTER DELETE ON fact REFERENCING OLD TABLE AS old_facts FOR EACH STATEMENT EXECUTE FUNCTION change_gone();

-- ---- The sequencer
-- At most lim committed rows of change_in, oldest id first, get their positions. -1: another pass runs now, and takes them. The first pass
-- of a day in a session makes that day's piece first, so a brain that stood still for days never writes into the default piece.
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
              RETURNING i.id, i.node),
       m AS (INSERT INTO public.change (pos, id, node, day) SELECT nextval('public.change_pos'), o.id, o.node, today
               FROM (SELECT * FROM t ORDER BY t.id) o RETURNING 1)
  SELECT count(*) INTO n FROM m;
  IF n > 0 THEN UPDATE public.change_top SET pos = currval('public.change_pos'), at = now(); END IF;
  RETURN n;
END$$;

-- The highest position given, 0 before the first: one row by its key.
CREATE FUNCTION core_change_mark() RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT t.pos FROM public.change_top t WHERE t.one), 0) $$;

-- ---- Pieces and the term
-- The piece of day d, made when it is missing. Rows of that day that already lie in the default piece move into it.
CREATE FUNCTION core_change_piece(d date) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE name text := 'change_' || to_char(d, 'YYYYMMDD');
BEGIN
  IF to_regclass('public.' || name) IS NOT NULL THEN RETURN; END IF;
  CREATE TEMP TABLE change_moved ON COMMIT DROP AS
    WITH m AS (DELETE FROM public.change_default c WHERE c.day = d RETURNING c.pos, c.id, c.node, c.day) SELECT * FROM m;
  EXECUTE format('CREATE TABLE public.%I PARTITION OF public.change FOR VALUES FROM (%L) TO (%L)', name, d, d + 1);
  EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY, FORCE ROW LEVEL SECURITY', name);
  INSERT INTO public.change (pos, id, node, day) SELECT m.pos, m.id, m.node, m.day FROM pg_temp.change_moved m;
  DROP TABLE pg_temp.change_moved;
END$$;
SELECT core_change_piece((now() AT TIME ZONE 'UTC')::date + g) FROM generate_series(0, 2) g;

-- The lowest position a reader's place stands at: the worker keeps its place in run_kept (work/runs.sql). The stream ends with its term
-- whatever its readers do: a place that has not moved for the term, or that holds no position, holds nothing, and the report names it
-- (core_change_places_ignored). A reader that stopped longer goes on from what is left. With no place kept nothing is held.
CREATE FUNCTION core_change_holds(k public.run_kept) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT k.slot = 'stream_place' AND coalesce(k.body->>'pos' ~ '^[0-9]{1,18}$', false)
     AND k.since >= now() - make_interval(days => public.core_keep_days('change_keep_days')) $$;
CREATE FUNCTION core_change_held() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(min((k.body->>'pos')::bigint), 9223372036854775807)
    FROM public.run_kept k WHERE k.slot = 'stream_place' AND public.core_change_holds(k) $$;
-- How many readers' places hold nothing: stood still past the stream's term, or hold no position. For the report.
CREATE FUNCTION core_change_places_ignored() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.run_kept k WHERE k.slot = 'stream_place' AND NOT public.core_change_holds(k) $$;

-- From the leader about once an hour, and once by the carry: the pieces for today, the two days after and any day whose rows lie in the
-- default piece, and the pieces past the term. A piece goes only when
-- it is older than change_keep_days and lies wholly below every reader's place, so none loses a row it has not passed. -> pieces dropped.
CREATE FUNCTION core_change_upkeep() RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET lock_timeout = '1s' AS $$
DECLARE keep int := public.core_keep_days('change_keep_days'); held bigint := public.core_change_held(); p record; hi bigint; n int := 0;
  today date := (now() AT TIME ZONE 'UTC')::date;
BEGIN
  PERFORM public.core_change_piece(today + g) FROM generate_series(0, 2) g;
  PERFORM public.core_change_piece(d.day) FROM (SELECT DISTINCT c.day FROM public.change_default c) d;   -- days a carry brought
  FOR p IN SELECT c.relname FROM pg_inherits h JOIN pg_class c ON c.oid = h.inhrelid
            WHERE h.inhparent = 'public.change'::regclass AND c.relname ~ '^change_[0-9]{8}$'
              AND to_date(right(c.relname, 8), 'YYYYMMDD') < today - keep ORDER BY 1 LOOP
    EXECUTE format('SELECT max(pos) FROM public.%I', p.relname) INTO hi;
    EXIT WHEN hi >= held;                             -- a reader is still inside it: it and every later one stay
    EXECUTE format('DROP TABLE public.%I', p.relname);
    n := n + 1;
  END LOOP;
  RETURN n;
END$$;

-- ---- Who may call these: the leader's sequencer and upkeep, and anyone the newest position. They answer counts and positions only.
GRANT EXECUTE ON FUNCTION core_change_seq(int), core_change_upkeep(), core_change_mark() TO core_app;
