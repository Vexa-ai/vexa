-- When a record was last used, as a day: node_now.used_on (records/life.sql). A use is a write of the record's text, a statement on it
-- by a person, a package or an automation, or its opening by id through the API. The day is kept, never who used it.
-- Writes keep the day in their own transaction; openings are gathered by the API in memory and sent here in one call a minute
-- (core_used). A row is written at most once a day: the day moves only forward, so further uses that day read one index entry and
-- write nothing.
-- A kind whose Type states stale_days may have its records unused that long marked stale (state 2): only while the setting life_used
-- is on, only by the call core_stale_mark, and a use makes the record live again. A stale record stays where it is, in every list and
-- every search: the mark hides nothing.
-- Only the functions here and in records/life.sql read node_now: it has no policy and the application has no right on it.
SET ROLE core_owner;

-- The last day a record shows a use of without its history: its last revision. A statement made before these functions is not
-- counted (history is not read to decide); from then on the trigger counts each one. Each record is read by its key.
CREATE FUNCTION core_used_last(n uuid) RETURNS date LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.at::date FROM public.node x WHERE x.id = n $$;
-- The same for these records; ids NULL: every record with a row in node_now.
CREATE FUNCTION core_used_rebuilt(ids uuid[] DEFAULT NULL) RETURNS TABLE (node uuid, used_on date) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT u.node, public.core_used_last(u.node)
    FROM (SELECT unnest(ids) AS node WHERE ids IS NOT NULL UNION ALL SELECT w.node FROM public.node_now w WHERE ids IS NULL) u
$$;

CREATE FUNCTION core_used_on() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT s.value = 'true' FROM public.core_setting s WHERE s.key = 'life_used'), false) $$;

-- ---- The writers
-- These records were used today: rows taken in id order, so two callers never wait on each other in a circle. A stale one is live again.
-- Called by the writers below; the application calls core_used.
CREATE FUNCTION core_used_mark(ids uuid[]) RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH due AS (SELECT w.node FROM public.node_now w WHERE w.node = ANY (ids) AND (w.used_on IS NULL OR w.used_on < current_date)
                ORDER BY w.node FOR UPDATE),
       done AS (UPDATE public.node_now w SET used_on = current_date, state = CASE WHEN w.state = 2 THEN 1 ELSE w.state END,
                       state_at = CASE WHEN w.state = 2 THEN now() ELSE w.state_at END
                  FROM due WHERE w.node = due.node RETURNING 1)
  SELECT count(*) FROM done $$;
-- The caller opened these records: only those it may see count.
CREATE FUNCTION core_used(ids uuid[]) RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_used_mark(public.core_may_see_any(ids)) $$;

-- A row made for a record, by its making or by the fill of node_now, starts at the last use its history shows.
CREATE FUNCTION node_used_first() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.used_on IS NULL THEN NEW.used_on := public.core_used_last(NEW.node); END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER node_used_first BEFORE INSERT ON node_now FOR EACH ROW EXECUTE FUNCTION node_used_first();

-- A new revision, or a statement that is not the core's own, a queue or erase mark, or an event from outside: the record was used
-- today.
CREATE FUNCTION node_used_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_TABLE_NAME = 'node' THEN PERFORM public.core_used_mark(ARRAY[NEW.id]);   -- a field is read only on the branch taken
  ELSE PERFORM public.core_used_mark(ARRAY[NEW.node]);
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER node_used_edit AFTER UPDATE ON node FOR EACH ROW WHEN (NEW.at IS DISTINCT FROM OLD.at) EXECUTE FUNCTION node_used_keep();
CREATE TRIGGER fact_used AFTER INSERT ON fact FOR EACH ROW
  WHEN (left(NEW.source, 4) <> 'core' AND left(NEW.source, 7) <> 'broker:' AND NEW.source NOT IN ('queue', 'erase'))
  EXECUTE FUNCTION node_used_keep();

-- ---- Stale: marked only for a kind whose Type states stale_days, and only while life_used is on
-- A kind declared in several places takes its longest term.
CREATE FUNCTION core_stale_terms() RETURNS TABLE (kind text, days int) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.kname, max((l.spec->'terms'->>'stale_days')::int)
    FROM public.landed_kind l
   WHERE jsonb_typeof(l.spec->'terms'->'stale_days') = 'number' AND (l.spec->'terms'->>'stale_days') ~ '^[0-9]{1,5}$'
   GROUP BY 1
$$;

-- At most n records live and unused past their kind's term become stale, read by the index of node_now by kind, state and day. Rows a
-- writer holds are passed over for the next call. The worker calls it. Returns the records marked.
CREATE FUNCTION core_stale_mark(n int) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t record; c bigint := 0; i bigint;
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() THEN RAISE EXCEPTION 'the stale mark is the worker''s' USING ERRCODE = '42501'; END IF;
  IF NOT public.core_used_on() THEN RETURN 0; END IF;
  FOR t IN SELECT * FROM public.core_stale_terms() ORDER BY 1 LOOP
    EXIT WHEN c >= n;
    WITH due AS (SELECT w.node FROM public.node_now w WHERE w.kind = t.kind AND w.state = 1 AND NOT w.pinned
                    AND w.used_on < current_date - t.days ORDER BY w.used_on, w.node LIMIT n - c FOR UPDATE SKIP LOCKED)
    UPDATE public.node_now w SET state = 2, state_at = now() FROM due WHERE w.node = due.node;
    GET DIAGNOSTICS i = ROW_COUNT;
    c := c + i;
  END LOOP;
  RETURN c;
END$$;

-- The stale records of one kind, the longest unused first, a page of at most n after the last one a page gave: the operator's question.
-- Only records the operator may see; nothing while life_used is off. Ids and days only: never who used a record.
CREATE FUNCTION core_stale_of(k text, n int, after_on date DEFAULT NULL, after uuid DEFAULT NULL)
RETURNS TABLE (node uuid, used_on date, stale_since timestamptz) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN RAISE EXCEPTION 'only the operator asks which records went stale' USING ERRCODE = '42501'; END IF;
  RETURN QUERY SELECT w.node, w.used_on, w.state_at FROM public.node_now w
   WHERE public.core_used_on() AND w.kind = k AND w.state = 2 AND NOT w.pinned
     AND (after_on IS NULL OR (w.used_on, w.node) > (after_on, after))
     AND w.node = ANY (public.core_may_see_any(ARRAY[w.node]))
   ORDER BY w.used_on, w.node LIMIT least(greatest(n, 0), 1000);
END$$;

-- ---- The fill, for rows older than these functions: 1,000 rows of node_now a batch in id order, for about ms milliseconds, behind a
-- cursor. One caller at a time; a row a writer holds is waited on within the caller's lock bound. A call that finds none left writes
-- used_on_filled. A database made new has nothing to fill.
INSERT INTO public.core_setting (key, value) VALUES ('used_on_filled', 'true');
CREATE FUNCTION core_used_filled() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'used_on_filled') $$;

CREATE FUNCTION core_used_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; after uuid; ids uuid[];
BEGIN
  IF NOT public.core_fill_may() THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  IF NOT public.core_now_filled() THEN RETURN 0; END IF;   -- it walks node_now: until record state is filled it would end too soon
  IF public.core_used_filled() OR NOT pg_try_advisory_xact_lock(hashtext('used_on_fill')) THEN RETURN 0; END IF;
  SELECT (s.value->>'after')::uuid INTO after FROM public.core_setting s WHERE s.key = 'used_on_fill';
  LOOP
    ids := ARRAY(SELECT w.node FROM public.node_now w WHERE after IS NULL OR w.node > after ORDER BY w.node LIMIT 1000);
    IF cardinality(ids) = 0 THEN
      DELETE FROM public.core_setting WHERE key = 'used_on_fill';
      INSERT INTO public.core_setting (key, value) VALUES ('used_on_filled', 'true') ON CONFLICT (key) DO NOTHING;
      RETURN c;
    END IF;
    WITH due AS (SELECT w.node FROM public.node_now w WHERE w.node = ANY (ids) ORDER BY w.node FOR UPDATE)
    UPDATE public.node_now w SET used_on = r.used_on FROM due, public.core_used_rebuilt(ids) r
     WHERE w.node = due.node AND r.node = due.node AND (w.used_on IS NULL OR w.used_on < r.used_on);
    after := ids[cardinality(ids)]; c := c + cardinality(ids);
    INSERT INTO public.core_setting (key, value) VALUES ('used_on_fill', jsonb_build_object('after', after))
      ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
    IF extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms THEN RETURN c; END IF;
  END LOOP;
END$$;

-- ---- The days against the history. A day later than the history's is an opening, and no fault; an earlier one is a use that was
-- missed. A row with no day is a fault once the fill is done.
CREATE FUNCTION core_used_diff() RETURNS TABLE (node uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT w.node, CASE WHEN w.used_on IS NULL THEN 'missing' WHEN w.used_on > current_date THEN 'ahead' ELSE 'behind' END
    FROM public.node_now w JOIN public.core_used_rebuilt() r ON r.node = w.node
   WHERE w.used_on < r.used_on OR w.used_on > current_date OR (w.used_on IS NULL AND public.core_used_filled())
$$;
CREATE FUNCTION core_used_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_used_diff() $$;
-- The days that differ are set to the history's day; a day of an opening that the history does not show stays.
CREATE FUNCTION core_used_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE ids uuid[] := ARRAY(SELECT d.node FROM public.core_used_diff() d ORDER BY 1);
BEGIN
  WITH due AS (SELECT w.node FROM public.node_now w WHERE w.node = ANY (ids) ORDER BY w.node FOR UPDATE)
  UPDATE public.node_now w SET used_on = CASE WHEN w.used_on > current_date THEN r.used_on ELSE greatest(w.used_on, r.used_on) END
    FROM due, public.core_used_rebuilt(ids) r WHERE w.node = due.node AND r.node = due.node;
  RETURN cardinality(ids);
END$$;

-- ---- Who may call these
-- The application says which records its caller opened and moves the fill on; the worker marks; the operator asks which went stale.
GRANT EXECUTE ON FUNCTION core_used(uuid[]), core_used_fill_more(numeric), core_stale_mark(int),
  core_stale_of(text, int, date, uuid) TO core_app;
