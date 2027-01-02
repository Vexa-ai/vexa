-- How a Right comes to its end: one gives it up, or its day is over; and what whoever had it is told of it. Whoever keeps the Group takes it back by the link itself (guard-rights.sql), and the last
-- Keeper does not go (rules.sql).
SET ROLE core_owner;

-- * Gives up what the caller was given in this Group. Its last Keeper is refused (rules.sql). Whoever is in it only because of the Group around it, or of another one, goes there.
CREATE FUNCTION core_leave("group" uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_by_hand();
BEGIN
  PERFORM public.core_lock_first('[{"kind": 3, "ends": true}]', true);                -- two Keepers leave at once: the second sees that the first is gone
  DELETE FROM public.link l WHERE l.src = me AND l.dst = core_leave."group" AND public.core_means(l.kind) = 'right';
  IF NOT FOUND THEN PERFORM public.core_refuse(NULL); END IF;
END$$;

-- * Writes down which Rights ran out, the oldest first, at most so many, and says how many: the turn of `told` writes the Fact (nodes/facts.sql). For the Worker. A Right gives nothing
-- from its end on, whether this was called or not. SKIP LOCKED: what somebody writes just now waits for the next minute.
CREATE FUNCTION core_time_is_up(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; ended int := 0;
BEGIN
  PERFORM public.core_must_be('worker');
  FOR r IN SELECT l.src, l.dst, l.kind FROM public.core_rights_that_end(least(greatest(coalesce(most, 1), 1), 1000)) e JOIN public.link l USING (src, dst, kind)
            WHERE l.until <= now() AND NOT l.told ORDER BY e.until FOR UPDATE OF l SKIP LOCKED LOOP
    UPDATE public.link l SET told = true WHERE l.src = r.src AND l.dst = r.dst AND l.kind = r.kind;
    ended := ended + 1;
  END LOOP;
  RETURN ended;
END$$;

-- * When my Right to change it ended, the latest of those that core_hears_of_ends lets me hear of. NULL: there was none, or it holds, or it is not told.
CREATE FUNCTION core_right_ended(node uuid) RETURNS timestamptz LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE h record;
BEGIN
  SELECT * INTO h FROM public.core_hears_of_ends(node);
  IF NOT FOUND THEN RETURN NULL; END IF;
  RETURN (                                                    -- each end is two Facts with one number: on the person, and on the Group
    SELECT max(ends.at) FROM public.fact mine JOIN public.fact there ON there.node = ANY (h.groups) AND there.tx = mine.tx AND there.source = 'core' AND there.body->>'side' = 'dst'
                                                                    AND there.body->>'lid' = mine.body->>'lid'
      CROSS JOIN LATERAL (SELECT CASE WHEN mine.body->'lapsed' = 'true' THEN (mine.body->>'until')::timestamptz WHEN h.taken AND mine.body->>'op' = 'link.remove' THEN mine.at END AS at) ends
     WHERE mine.node = h.who AND mine.source = 'core' AND mine.body->>'side' = 'src' AND mine.body->>'kind' = ANY (h.kinds) AND (h.taken OR ends.at > h.after));
END$$;
