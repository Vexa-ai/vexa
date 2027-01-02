-- How far each reader got, so that after a restart it goes on from its own place: one row of `cursor` each. Most are written in the same write as what was done up to there, so a
-- crash passes nothing by and does nothing twice.
--   changes    the Worker in the news: {"pos": the number of the last change it dealt with}. In the line without a source: for the Automations. In the line whose source
--              is the Worker itself: for what ends with its owner (work/owned.sql). In a line with another source: for what begins on account of that Node alone, which had too
--              many runs waiting and is read on later (core_queue_run). It goes when that one has caught up
--   schedule   an Automation by its clock. In the line without a source: {"schedule": as it stands, "since": from when to count, "slot": the newest that was queued}. A slot is
--              one moment of a schedule, as a number. In the line whose source is the Automation itself: how far it got in a long list of Nodes, of which each run does a part
--   outside    an Automation in an outside service, for each Mapping, and for each Node it reads for. And two of the Worker's own (api/connections): when a person's
--              Connection last answered; and, in the line without a source, what it still has to end outside
--   upkeep     the Worker in all Nodes of a Kind, of which each call does a stretch, the oldest first. Its own line: for how long they stay (packages/terms.sql). That of a Kind: for
--              its new form (packages/new-form.sql). That of a Package: for the Kinds it left behind (packages/left-behind.sql)
-- How far a job got, and what it read, stand there too, and are of work/sessions.sql alone; and when a guest was last at a Site, of site.sql alone.
SET ROLE core_owner;

-- * Where it stands, and when it last said so. No line: it never began.
CREATE FUNCTION core_place_of(reader uuid, what text, source uuid DEFAULT NULL, node uuid DEFAULT NULL) RETURNS TABLE (value jsonb, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('worker');
  RETURN QUERY SELECT c.value, c.at FROM public.cursor c
    WHERE c.reader = core_place_of.reader AND c.what = core_place_of.what AND c.source IS NOT DISTINCT FROM core_place_of.source AND c.node IS NOT DISTINCT FROM core_place_of.node;
END$$;

-- * It got as far as this. `since` moves only when the value does, so one that stands still is seen. The last slot of a clock is moved by queueing its run (core_queue_run), in one write, and not here.
-- Without a value the line goes: there is nothing left to read from there.
CREATE FUNCTION core_save_place(reader uuid, what text, source uuid, node uuid, value jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('worker');
  IF core_save_place.value IS NULL THEN
    DELETE FROM public.cursor c WHERE c.reader = core_save_place.reader AND c.what = core_save_place.what AND c.source IS NOT DISTINCT FROM core_save_place.source AND c.node IS NOT DISTINCT FROM core_save_place.node;
    RETURN; END IF;
  INSERT INTO public.cursor AS c (reader, what, source, node, value)
    VALUES (core_save_place.reader, core_save_place.what, core_save_place.source, core_save_place.node, core_save_place.value)
    ON CONFLICT ON CONSTRAINT cursor_reader_what_source_node_key DO UPDATE
      SET value = EXCLUDED.value, at = now(), since = CASE WHEN c.value = EXCLUDED.value THEN c.since ELSE now() END;
END$$;

-- * Who is behind in the news, for they had too many runs waiting, and up to where each was read.
CREATE FUNCTION core_places_behind() RETURNS TABLE (share uuid, pos bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('worker');
  RETURN QUERY SELECT c.source, (c.value->>'pos')::bigint FROM public.cursor c WHERE c.reader = public.core_worker_account() AND c.what = 'changes' AND c.source <> c.reader ORDER BY c.source;
END$$;

-- * No change from before this is read again for an Automation, so what one of them started may go when its days are over. An hour is left between. A place that has stood
-- still for as long as changes are kept holds nothing up: its reader goes on from what is left. While there is no place, the Worker begins from now.
CREATE FUNCTION core_read_since() RETURNS timestamptz LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE kept timestamptz := public.core_kept_since('change_keep_days'); places int; oldest timestamptz;
BEGIN
  SELECT count(*), min(c.since) FILTER (WHERE (c.since >= kept) IS NOT FALSE) INTO places, oldest
    FROM public.cursor c WHERE c.reader = public.core_worker_account() AND c.what = 'changes' AND c.source IS DISTINCT FROM c.reader;
  RETURN CASE WHEN places = 0 THEN 'infinity' ELSE coalesce(oldest, kept) - interval '1 hour' END;
END$$;

-- ---- The clock

-- * From when to count, and the last slot that was queued. Another schedule than before begins anew, from when the Automation was written. One that was installed
-- again with the same schedule is left as it is, so a slot that came before the install is still its own.
CREATE FUNCTION core_due(automation uuid, schedule jsonb) RETURNS TABLE (since timestamptz, slot bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('worker');
  INSERT INTO public.cursor AS c (reader, what, value)
    SELECT n.id, 'schedule', jsonb_build_object('schedule', core_due.schedule, 'since', n.at) FROM public.node n WHERE n.id = core_due.automation
    ON CONFLICT ON CONSTRAINT cursor_reader_what_source_node_key DO UPDATE SET value = EXCLUDED.value, since = now(), at = now()
      WHERE c.value->'schedule' IS DISTINCT FROM EXCLUDED.value->'schedule';
  RETURN QUERY SELECT (c.value->>'since')::timestamptz, (c.value->>'slot')::bigint FROM public.cursor c WHERE c.reader = core_due.automation AND c.what = 'schedule' AND c.source IS NULL;
END$$;

-- * A slot was queued. For core_queue_run, in the same write. The newest stays, whichever process says it last.
CREATE FUNCTION core_slot_queued(automation uuid, slot bigint) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  UPDATE public.cursor c SET value = c.value || jsonb_build_object('slot', core_slot_queued.slot), since = now(), at = now()
   WHERE c.reader = core_slot_queued.automation AND c.what = 'schedule' AND c.source IS NULL AND coalesce((c.value->>'slot')::bigint < core_slot_queued.slot, true) $$;
