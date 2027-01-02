-- How much may be used of something, and how much is: exact under any number of callers.
-- The limit is the value of a Setting, whose key is `what`: for one Account, or for everybody (nodes/settings.sql). No copy of it stands here. What was used
-- is one row of `usage`: for a key that ends in _day one for each day, by UTC; for any other a single one, that is never set back to nought.
-- To ask whether something may be used and to use it is one call, so nobody can forget the second.
SET ROLE core_owner;

-- ---- What others call

-- * Uses so much of it, for oneself. All who use the same wait for one another at its row, so two do not take the last one together. Past the limit nothing is
-- counted, and nothing else of that write stays either.
-- What a program uses for itself counts for its person too, and at a job of theirs for both: so all their programs together use no more than one person may.
-- The Brain itself and an Automation are not counted: a run has bounds of its own (ring_writes, chain_a_minute, for_each_nodes), and here all runs would wait for one another at one row.
CREATE FUNCTION core_spend(what text, how_much bigint) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE x uuid; now_used bigint;
BEGIN
  IF public.core_comes_by('worker', 'connection', 'automation') = 'yes' THEN RETURN; END IF;
  FOR x IN SELECT DISTINCT u FROM unnest(ARRAY[public.core_caller(), (public.core_acting()).program, public.core_person()]) u
            WHERE u IS NOT NULL ORDER BY u LOOP                          -- always in one order, so that two never wait for each other
    INSERT INTO public.usage AS u (node, what, day, used) VALUES (x, core_spend.what, public.core_day_of(core_spend.what), how_much)
      ON CONFLICT ON CONSTRAINT usage_once DO UPDATE SET used = u.used + how_much RETURNING u.used INTO now_used;
    IF now_used > public.core_number(what, x) THEN
      RAISE EXCEPTION 'past the limit %', what USING ERRCODE = 'VX001', DETAIL = jsonb_build_object('what', what, 'until', public.core_nought_at(public.core_day_of(what)))::text; END IF;
  END LOOP;
END$$;

-- * A line for each thing that was counted for this Node, or for oneself, today or for good.
CREATE FUNCTION core_used(node uuid DEFAULT NULL) RETURNS TABLE (what text, most bigint, used bigint, until timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE x uuid := coalesce(node, public.core_caller());
BEGIN
  IF x <> public.core_caller() THEN PERFORM public.core_must_keep(x, looks => true); END IF;
  RETURN QUERY SELECT u.what, (s.value #>> '{}')::bigint, u.used, public.core_nought_at(u.day)
    FROM public.usage u JOIN public.core_settings(x) s ON s.key = u.what
   WHERE u.node = x AND u.day IS NOT DISTINCT FROM public.core_day_of(u.what) ORDER BY u.what;
END$$;

-- * The counts of days that are over. One without a day stays as long as its Node.
CREATE FUNCTION core_end_counts(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n int;
BEGIN
  DELETE FROM public.usage u WHERE (u.node, u.what, u.day) IN (
    SELECT o.node, o.what, o.day FROM public.usage o WHERE o.day < (public.core_kept_since('usage_keep_days') AT TIME ZONE 'UTC')::date ORDER BY o.day LIMIT most FOR UPDATE SKIP LOCKED);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END$$;

-- ---- What only this file uses

-- The day a key is counted for; NULL: for good.
CREATE FUNCTION core_day_of(what text) RETURNS date LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN right(what, 4) = '_day' THEN (now() AT TIME ZONE 'UTC')::date END $$;

-- When it begins at nought again.
CREATE FUNCTION core_nought_at(day date) RETURNS timestamptz LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT (day + 1)::timestamp AT TIME ZONE 'UTC' $$;
