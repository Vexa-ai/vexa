-- The queue of the deletes people start themselves (api/signin/account_end.py): one row a start, by the start's hash. What the person
-- decided stands on the person's own node; this row only says when to look, and whether looking is over. An open row is read by an index
-- over the open ones alone; a closed one is taken away two days after it closed, by the next closing. Only the operator writes and reads it.
SET ROLE core_owner;

CREATE TABLE own_delete (
  start   text PRIMARY KEY CHECK (start ~ '^[0-9a-f]{64}$'),   -- the hash of the start: the only name the log gives a delete
  person  uuid NOT NULL,
  due     timestamptz NOT NULL,                                -- not looked at before this
  mark    jsonb,                                               -- the fast mark it was started by: the marker's revision, when and in what
  started timestamptz NOT NULL DEFAULT now(),
  closed  timestamptz,                                         -- erased, cancelled, or its start never written: none while open
  CHECK (mark IS NULL OR jsonb_typeof(mark) = 'object')
);
CREATE INDEX own_delete_open ON own_delete (due) WHERE closed IS NULL;
CREATE INDEX own_delete_closed ON own_delete (closed) WHERE closed IS NOT NULL;
CREATE INDEX own_delete_person ON own_delete (person, started);
ALTER TABLE own_delete ENABLE ROW LEVEL SECURITY;              -- no policy: only the owner's functions read it
ALTER TABLE own_delete FORCE ROW LEVEL SECURITY;

CREATE FUNCTION core_own_delete_operator() RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'the queue of own deletes is the brain''s own' USING ERRCODE = '42501';
  END IF;
END$$;

-- A start is due at `due`. Its row is made, or a later due moves it on; a closed row stays closed.
CREATE FUNCTION core_own_delete_due(start text, person uuid, due timestamptz, mark jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  PERFORM public.core_own_delete_operator();
  INSERT INTO public.own_delete AS d (start, person, due, mark)
  VALUES (core_own_delete_due.start, core_own_delete_due.person, core_own_delete_due.due, core_own_delete_due.mark)
  ON CONFLICT (start) DO UPDATE SET due = greatest(d.due, EXCLUDED.due), mark = coalesce(EXCLUDED.mark, d.mark)
   WHERE d.closed IS NULL AND d.person = EXCLUDED.person;
END$$;

-- Looking at a start is over. Up to 100 rows closed more than two days ago go with it.
CREATE FUNCTION core_own_delete_close(start text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  PERFORM public.core_own_delete_operator();
  UPDATE public.own_delete d SET closed = now() WHERE d.start = core_own_delete_close.start AND d.closed IS NULL;
  DELETE FROM public.own_delete d WHERE d.start IN (
    SELECT o.start FROM public.own_delete o WHERE o.closed < now() - interval '2 days' ORDER BY o.closed LIMIT 100 FOR UPDATE SKIP LOCKED);
END$$;

-- The open starts whose due has passed, the soonest first, at most `lim`; and when the next open one is due (none: no open start).
CREATE FUNCTION core_own_deletes_due(lim integer) RETURNS TABLE (start text, person uuid, due timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  PERFORM public.core_own_delete_operator();
  RETURN QUERY SELECT d.start, d.person, d.due FROM public.own_delete d WHERE d.closed IS NULL AND d.due <= now()
    ORDER BY d.due LIMIT least(greatest(coalesce(lim, 0), 0), 1000);
END$$;

CREATE FUNCTION core_own_delete_next() RETURNS timestamptz
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_own_delete_operator();
  RETURN (SELECT min(d.due) FROM public.own_delete d WHERE d.closed IS NULL);
END$$;

-- How many deletes a person started in the last day, cancelled ones too, and the hash of the last.
CREATE FUNCTION core_own_delete_starts(person uuid) RETURNS TABLE (n bigint, last text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  PERFORM public.core_own_delete_operator();
  RETURN QUERY SELECT count(*), (array_agg(d.start ORDER BY d.started DESC))[1] FROM public.own_delete d
    WHERE d.person = core_own_delete_starts.person AND d.started > now() - interval '1 day';
END$$;

GRANT EXECUTE ON FUNCTION core_own_delete_due(text, uuid, timestamptz, jsonb), core_own_delete_close(text), core_own_deletes_due(integer),
  core_own_delete_next(), core_own_delete_starts(uuid) TO core_app;
