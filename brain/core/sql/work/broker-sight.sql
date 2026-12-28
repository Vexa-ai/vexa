-- The broker's sight of a person's record that a failed connect could not take back: one row until the worker takes it back.
-- A connect gives the broker's identity a `see` link onto the person's own record; when the connect fails and the person's own unlink
-- fails too, the person is told and a row is left here (core_sight_due_add, as that person). The worker reads the rows whose time
-- came (core_sight_due_take, by the index on due), unlinks as the person, and removes the row (core_sight_due_done) once the link is
-- gone: taken back, or gone with its record. A row whose unlink fails again waits twice as long as the last time, from a minute up to
-- 17 hours, and is tried again: the sight stays to be taken back, and a row that keeps failing costs about one try in 17 hours, not one a minute. A later connect that
-- goes through keeps the sight, and drops the row (core_sight_due_keep).
SET ROLE core_owner;

CREATE TABLE sight_due (
  person uuid        NOT NULL,
  broker uuid        NOT NULL,
  record uuid        NOT NULL,
  due    timestamptz NOT NULL,
  tries  int         NOT NULL DEFAULT 0,   -- how often its unlink was tried
  PRIMARY KEY (person, broker, record)
);
CREATE INDEX sight_due_due ON sight_due (due);
REVOKE ALL ON sight_due FROM PUBLIC;
ALTER TABLE sight_due ENABLE ROW LEVEL SECURITY;   -- no policy: only the functions below, as its owner, read or write it
ALTER TABLE sight_due FORCE ROW LEVEL SECURITY;

-- The caller's own sight to take back later: at most 100 rows a person (54000 past it); the same one again only moves its time.
CREATE FUNCTION core_sight_due_add(broker uuid, record uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller();
BEGIN
  IF broker IS NULL OR record IS NULL THEN RAISE EXCEPTION 'a broker and a record' USING ERRCODE = '22023'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.sight_due s WHERE s.person = me AND s.broker = core_sight_due_add.broker AND s.record = core_sight_due_add.record)
     AND (SELECT count(*) FROM public.sight_due s WHERE s.person = me) >= 100 THEN
    RAISE EXCEPTION 'too many sights waiting for this person' USING ERRCODE = '54000';
  END IF;
  INSERT INTO public.sight_due (person, broker, record, due) VALUES (me, broker, record, now() + interval '60 seconds')
    ON CONFLICT ON CONSTRAINT sight_due_pkey DO UPDATE SET due = EXCLUDED.due;
END$$;

-- The caller's own: a connect that went through keeps the broker's sight, so a taking back still waiting for it is dropped.
CREATE FUNCTION core_sight_due_keep(broker uuid, record uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.sight_due s WHERE s.person = public.core_caller() AND s.broker = core_sight_due_keep.broker
                                   AND s.record = core_sight_due_keep.record;
END$$;

-- The worker's: at most `most` rows (up to 100) whose time came, oldest first; each is given its next time now, so one whose unlink
-- fails waits its turn and a second worker never takes it at once.
CREATE FUNCTION core_sight_due_take(most int) RETURNS TABLE (person uuid, broker uuid, record uuid) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'sights are taken back by the worker' USING ERRCODE = '42501';
  END IF;
  RETURN QUERY UPDATE public.sight_due s SET due = now() + make_interval(secs => 60 * 2 ^ least(s.tries, 10)), tries = s.tries + 1
    WHERE (s.person, s.broker, s.record) IN (
      SELECT o.person, o.broker, o.record FROM public.sight_due o WHERE o.due <= now() ORDER BY o.due
       LIMIT least(greatest(coalesce(most, 0), 0), 100) FOR UPDATE SKIP LOCKED)
    RETURNING s.person, s.broker, s.record;
END$$;

-- The worker's: the sight is gone, so is its row.
CREATE FUNCTION core_sight_due_done(person uuid, broker uuid, record uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'sights are taken back by the worker' USING ERRCODE = '42501';
  END IF;
  DELETE FROM public.sight_due s WHERE s.person = core_sight_due_done.person AND s.broker = core_sight_due_done.broker
                                   AND s.record = core_sight_due_done.record;
END$$;

GRANT EXECUTE ON FUNCTION core_sight_due_add(uuid, uuid), core_sight_due_keep(uuid, uuid), core_sight_due_take(int), core_sight_due_done(uuid, uuid, uuid) TO core_app;
