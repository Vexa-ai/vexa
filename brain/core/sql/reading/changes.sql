-- What changed: every Fact gets a number, in the order the writes ended, and whoever follows goes on from the last number they read.
--
-- A write leaves its Facts in `change` without a number. One process at a time gives the next numbers to those whose write is over. The row of a write that still
-- goes on is not seen by it and waits for a later turn, so a slow write holds up only itself. A turn ends before the next begins, so a later turn gives higher
-- numbers: reading «above the last one read» loses nothing and repeats nothing.
--
-- `change` holds ids only. It is cut into one piece a day, and a piece goes whole once its days are over (the Setting change_keep_days) and every reader is past it.
-- The piece of a new day is empty, and what PostgreSQL has counted of it is soon wrong. So whoever reads by number is told not to read it whole (enable_seqscan).
SET ROLE core_owner;

-- ---- What others call

-- * What the caller sees of the changes after that number, in order, and a last line that says where to go on. Which Nodes they see is asked once for a page. An edit
-- brings the text before it to whoever may recall it. That a Right ran out is told to whoever had it, though they see the Node no more:
-- if they ask for themselves, and not to a program that asks for its person.
CREATE FUNCTION core_changes(after bigint, nodes uuid[], most int, upto bigint DEFAULT NULL)
RETURNS TABLE (number bigint, id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz, more boolean, lost boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE newest bigint := public.core_newest_number(); stop bigint := least(newest, upto);
        numbers bigint[]; facts bigint[]; on_nodes uuid[]; on_these uuid[]; seen uuid[]; recalled uuid[];
        for_myself constant boolean := public.core_for_myself() IS NOT NULL;
BEGIN
  PERFORM public.core_caller();
  IF after IS NULL THEN
    RETURN QUERY SELECT newest, NULL::bigint, NULL::uuid, NULL::jsonb, NULL::text, NULL::uuid, NULL::timestamptz, false, false; RETURN; END IF;

  IF nodes IS NULL THEN
    SELECT array_agg(p.number ORDER BY p.number), array_agg(p.fact ORDER BY p.number), array_agg(p.node ORDER BY p.number) INTO numbers, facts, on_nodes
      FROM (SELECT c.number, c.fact, c.node FROM public.change c WHERE c.number > after AND c.number <= stop ORDER BY c.number LIMIT most) p;
  ELSE
    SELECT array_agg(p.number ORDER BY p.number), array_agg(p.fact ORDER BY p.number), array_agg(p.node ORDER BY p.number) INTO numbers, facts, on_nodes
      FROM (SELECT x.number, x.fact, x.node FROM (SELECT DISTINCT unnest(nodes)) u(node)
             CROSS JOIN LATERAL (SELECT c.number, c.fact, c.node FROM public.change c WHERE c.node = u.node AND c.number > after AND c.number <= stop ORDER BY c.number LIMIT most) x
             ORDER BY x.number LIMIT most) p;
  END IF;
  on_these := ARRAY(SELECT DISTINCT unnest(on_nodes));
  seen := ARRAY(SELECT a.id FROM public.core_access(on_these) a); recalled := ARRAY(SELECT public.core_recalls(on_these));
  RETURN QUERY
    SELECT p.number, f.id, f.node, public.core_fact_told(f.body, f.before, f.source, f.node = ANY (recalled)), f.source, f.by, f.at, NULL::boolean, NULL::boolean
      FROM unnest(numbers, facts, on_nodes) p(number, fact, node) JOIN public.fact f ON f.node = p.node AND f.id = p.fact
     WHERE CASE WHEN f.source = 'core' AND f.body ? 'lapsed' THEN for_myself OR f.node = ANY (recalled) ELSE f.node = ANY (seen) END
       AND public.core_fact_seen(f.node, f.source, f.body, f.by, f.node = ANY (recalled))
     ORDER BY p.number;
  -- a full page: from its last number. Else all up to `stop` was gone through, though most of it may be on other Nodes
  RETURN QUERY
    SELECT greatest(e.reached, after), NULL::bigint, NULL::uuid, NULL::jsonb, NULL::text, NULL::uuid, NULL::timestamptz, e.reached < newest,
           public.core_changes_lost(after)
      FROM (SELECT CASE WHEN cardinality(numbers) = most THEN numbers[most] ELSE stop END AS reached) e;
END$$;

-- * Which Nodes changed after that number, and up to the other one, so that those who wait for one of them look again. It names Nodes that nobody judged, so only the Brain's own work asks.
CREATE FUNCTION core_changed_nodes(after bigint, most int, till bigint DEFAULT NULL) RETURNS TABLE (upto bigint, nodes uuid[], whole boolean, more boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET enable_seqscan = off AS $$
DECLARE newest bigint := least(public.core_newest_number(), till); numbers_most int := 4 * most;
BEGIN
  PERFORM public.core_must_be('worker');
  IF after IS NULL OR after >= newest THEN RETURN QUERY SELECT greatest(newest, after), NULL::uuid[], false, false; RETURN; END IF;
  RETURN QUERY
    WITH next AS MATERIALIZED (SELECT c.number, c.node FROM public.change c WHERE c.number > after AND c.number <= newest ORDER BY c.number LIMIT numbers_most),
         named AS MATERIALIZED (SELECT DISTINCT n.node FROM next n LIMIT most + 1),
         reached AS (SELECT CASE WHEN count(*) = numbers_most THEN max(n.number) ELSE newest END AS number FROM next n)
    SELECT r.number, CASE WHEN w.whole THEN NULL ELSE ARRAY(SELECT d.node FROM named d) END, w.whole, r.number < newest
      FROM reached r, (SELECT count(*) > most AS whole FROM named) w;
END$$;

-- * Gives the next numbers to at most so many changes whose write is over, the oldest Fact first. -1: another process does it now, and takes them.
CREATE FUNCTION core_number_changes(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET enable_seqscan = off SET lock_timeout = '1s' AS $$
DECLARE given int;
BEGIN
  PERFORM public.core_must_be('worker');
  IF NOT pg_try_advisory_xact_lock(hashtextextended('the numbers of changes', 0)) THEN RETURN -1; END IF;
  WITH next AS MATERIALIZED (SELECT c.day, c.node, c.fact FROM public.change c WHERE c.number IS NULL ORDER BY c.number, c.fact
                              LIMIT most FOR UPDATE SKIP LOCKED),
       numbered AS MATERIALIZED (SELECT nextval('public.change_number') AS number, n.* FROM (SELECT * FROM next ORDER BY next.fact) n)
  UPDATE public.change c SET number = n.number FROM numbered n WHERE c.day = n.day AND c.node = n.node AND c.fact = n.fact AND c.number IS NULL;
  GET DIAGNOSTICS given = ROW_COUNT;
  RETURN given;
END$$;

-- * Is a change after that number gone already: whoever stands there cannot learn from the news what happened, and looks at everything once.
CREATE FUNCTION core_changes_lost(after bigint) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp SET enable_seqscan = off AS $$
  SELECT coalesce(after < (SELECT min(c.number) FROM public.change c) - 1, false) $$;

-- Takes out at most so many days whose time is over, and makes the days that come. A day stays while a change in it has no number or a reader is not past it, and the
-- one with the highest number stays always: from it a reader learns where the end is. A reader whose place has not moved for as long as changes are kept, or says no
-- number, holds nothing: it is told that a part is lost, and reads all again. It waits a second for the writers; else it is tried again at the next turn.
CREATE FUNCTION core_end_changes(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET lock_timeout = '1s' AS $$
DECLARE today date := (now() AT TIME ZONE 'UTC')::date; days int := public.core_number('change_keep_days')::int; ended int := 0; the_day date; piece text; highest bigint; unnumbered boolean;
  held_from bigint := least(public.core_newest_number(), (
    SELECT min((c.value->>'pos')::bigint) + 1 FROM public.cursor c
     WHERE c.reader = public.core_worker_account() AND c.what = 'changes' AND c.value->>'pos' ~ '^[0-9]{1,18}$' AND (c.since >= now() - make_interval(days => days)) IS NOT FALSE));
BEGIN
  FOR the_day IN SELECT today + n FROM generate_series(0, 2) n UNION SELECT c.day FROM public.change_default c LOOP PERFORM public.core_make_change_day(the_day); END LOOP;
  FOR piece IN SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
                WHERE i.inhparent = 'public.change'::regclass AND CASE WHEN c.relname ~ '^change_[0-9]{8}$' THEN to_date(right(c.relname, 8), 'YYYYMMDD') < today - days ELSE false END ORDER BY 1 LOOP
    EXIT WHEN ended >= most;
    EXECUTE format('SELECT max(c.number), coalesce(bool_or(c.number IS NULL), false) FROM public.%I c', piece) INTO highest, unnumbered;
    EXIT WHEN unnumbered OR highest >= held_from;
    LOCK TABLE public.fact IN SHARE ROW EXCLUSIVE MODE;      -- `fact` first, as every writer takes the two: the other way round they would wait for each other
    EXECUTE format('DROP TABLE public.%I', piece);
    ended := ended + 1;
  END LOOP;
  RETURN ended;
END$$;

-- * The highest number there is; 0 before the first. From the rows and never from the counter: that one has also counted numbers that are just being given, and a
-- reader who went there would miss them.
CREATE FUNCTION core_newest_number() RETURNS bigint LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET enable_seqscan = off AS $$
BEGIN
  RETURN coalesce((SELECT max(c.number) FROM public.change c), 0);
END$$;

-- ---- What only this file uses

-- Every Fact is news, whoever adds it, but for one that is quiet (access/guard-facts.sql): else everybody who has such a Node open would look again whenever a stranger
-- ties something to it. A quiet one of a Right has its number all the same, and is told to nobody but whoever had it (core_fact_seen): by it the Worker knows who gets a Tool now.
CREATE FUNCTION core_note_change() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.change (node, fact) SELECT f.node, f.id FROM added f WHERE f.source <> 'core' OR NOT f.body ? 'quiet'
      OR CASE WHEN f.body ? 'side' THEN public.core_means((f.body->>'kind')::smallint) = 'right' ELSE false END;
  RETURN NULL;
END$$;
CREATE TRIGGER c_change AFTER INSERT ON fact REFERENCING NEW TABLE AS added FOR EACH STATEMENT EXECUTE FUNCTION core_note_change();

-- The piece for this day, unless it is there. Changes of the day that came before their piece was made lie in the default one, and move over.
CREATE FUNCTION core_make_change_day(the_day date) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE piece text := 'change_' || to_char(the_day, 'YYYYMMDD'); moved public.change[];
BEGIN
  IF to_regclass('public.' || piece) IS NOT NULL THEN RETURN; END IF;
  LOCK TABLE public.fact IN SHARE ROW EXCLUSIVE MODE;
  WITH gone AS (DELETE FROM public.change_default c WHERE c.day = the_day RETURNING c.number, c.node, c.fact, c.day)
    SELECT array_agg(ROW(g.number, g.node, g.fact, g.day)::public.change) INTO moved FROM gone g;
  EXECUTE format('CREATE TABLE public.%I PARTITION OF public.change FOR VALUES FROM (%L) TO (%L)', piece, the_day, the_day + 1);
  EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY, FORCE ROW LEVEL SECURITY', piece);
  INSERT INTO public.change (number, node, fact, day) SELECT m.number, m.node, m.fact, m.day FROM unnest(moved) m;
END$$;
SELECT core_make_change_day((now() AT TIME ZONE 'UTC')::date + n) FROM generate_series(0, 2) n;
