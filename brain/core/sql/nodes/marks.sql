-- What one write notes for itself: that it is an erase, that the Brain writes by itself, whose holders are to be written again when it is over. Only the database's own functions
-- note anything, so nobody who calls can pass for an erase. The notes are gone when the write is over. Which words there are: tables/tables.sql.
SET ROLE core_owner;

-- * Makes a note until the end of this write. The same twice is one. A Node that is gone already needs none.
CREATE FUNCTION core_mark(what text, node uuid DEFAULT NULL) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.mark (what, node) SELECT core_mark.what, core_mark.node WHERE core_mark.node IS NULL OR EXISTS (SELECT 1 FROM public.node n WHERE n.id = core_mark.node) ON CONFLICT DO NOTHING;
END$$;

-- * Was it noted in this write; with NULL, about any Node. A write that has changed nothing yet has no number, and noted nothing.
CREATE FUNCTION core_marked(what text, node uuid DEFAULT NULL) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN EXISTS (SELECT 1 FROM public.mark m WHERE m.tx = pg_current_xact_id_if_assigned() AND m.what = $1 AND ($2 IS NULL OR m.node = $2));
END$$;

-- * Takes the note back before the write is over: what it let through is let through no longer.
CREATE FUNCTION core_unmark(what text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.mark m WHERE m.tx = pg_current_xact_id_if_assigned() AND m.what = $1;
END$$;

-- At the end of the write each note goes. zz: after whoever works it off at that same moment (reading/holders.sql).
CREATE FUNCTION core_mark_ends() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.mark m WHERE m.tx = NEW.tx AND m.what = NEW.what AND m.node IS NOT DISTINCT FROM NEW.node;
  RETURN NULL;
END$$;
CREATE CONSTRAINT TRIGGER zz_ends AFTER INSERT ON mark DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION core_mark_ends();

-- What is only tried is never kept. core_act_as notes `tried` when somebody comes to try, and when the transaction closes the database itself says no: whatever the
-- API forgets, nothing of it stays. Nobody can take this back: it was put down for the end the moment the note was made.
CREATE FUNCTION core_never_kept() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RAISE EXCEPTION 'this was only tried: nothing of it is kept' USING ERRCODE = '25006';
END$$;
CREATE CONSTRAINT TRIGGER a_never_kept AFTER INSERT ON mark DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.what = 'tried') EXECUTE FUNCTION core_never_kept();

-- ---- What the Brain does by itself
-- A new Account, a join both sides agreed to, what goes with a Group that moves: whoever calls has no Right to these, so they are not asked. What nobody may do (core_never)
-- stays refused.

-- * From here on. True when this call began it: give that to core_end_by_itself, so that whoever began it ends it.
CREATE FUNCTION core_begin_by_itself() RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_marked('sweep') THEN RETURN false; END IF;
  PERFORM public.core_mark('sweep');
  RETURN true;
END$$;

-- * Until here.
CREATE FUNCTION core_end_by_itself(began boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF began THEN PERFORM public.core_unmark('sweep'); END IF;
END$$;
