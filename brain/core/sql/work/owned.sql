-- What belongs to another Node ends with it (life/ends.sql). Which Nodes are to be looked at? The news says it: the upkeep reads every change once, from the place
-- it kept, and looks at what those changes may have made due. So a minute in which nothing ended costs nothing, however many Nodes belong to others.
--
-- The place is the Worker's line `changes` in `cursor` whose source is the Worker itself: {"pos": the number of the last change that is dealt with}. It moves in the
-- same write as the ends, and only when nothing up to there is left to do: after a crash the same changes are read once more, and what ended already is not due again.
-- Numbers are given to writes that are over (reading/changes.sql), so one that ends late has a higher number and is not passed by.
--
-- Without a place, or when changes behind it are gone, the news cannot say it. Then every Node that belongs to another is looked at once, in the order of their ids:
-- {"pos": the newest change when that began, "past": the last Node looked at}. What changes meanwhile is read after it.
SET ROLE core_owner;

-- ---- What others call

-- * Goes on, by at most so many changes, and as many Nodes that end or come back. How many those were; as many as `most`: there is more. What such a Node owns itself is
-- due by its own end, which is a change like any other.
CREATE FUNCTION core_follow_ends(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET enable_seqscan = off AS $$
DECLARE me constant uuid := public.core_worker_account(); newest constant bigint := public.core_newest_number(); place jsonb := (SELECT p.value FROM public.core_place_of(me, 'changes', me) p);
        pos bigint := (place->>'pos')::bigint; upto bigint; parts uuid[]; n int; more boolean;
BEGIN
  IF pos IS NULL OR public.core_changes_lost(pos) THEN pos := newest; place := jsonb_build_object('pos', pos, 'past', '00000000-0000-0000-0000-000000000000'); END IF;

  IF place ? 'past' THEN
    parts := ARRAY(SELECT DISTINCT l.src FROM public.link l WHERE l.kind = 6 AND l.src > (place->>'past')::uuid ORDER BY l.src LIMIT most);
    n := public.core_end_owned(parts, most);
    more := cardinality(parts) = most;
    place := CASE WHEN more THEN place || jsonb_build_object('past', parts[most]) ELSE place - 'past' END;
  ELSE
    upto := greatest(pos, least(newest, pos + most));
    parts := public.core_parts_to_look_at(pos, upto);
    n := public.core_end_owned(parts, most);
    more := n >= most OR upto < newest;
    IF n < most THEN place := jsonb_build_object('pos', upto); END IF;            -- else some may be left of these: the same changes again
  END IF;

  PERFORM public.core_save_place(me, 'changes', me, NULL, place);
  RETURN CASE WHEN more THEN most ELSE n END;
END$$;

-- ---- What only this file uses

-- Which Nodes may have to end or come back because of these changes: what belongs to a Node that ended or came back; and a Node that got or lost
-- an owner, or is installed nowhere any more. Whether one of them does, life/ends.sql says.
CREATE FUNCTION core_parts_to_look_at(after bigint, upto bigint) RETURNS uuid[] LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp SET enable_seqscan = off AS $$
  WITH news AS MATERIALIZED (
    SELECT f.node, f.body->>'op' IN ('node.end', 'node.unend') AS itself FROM public.change c JOIN public.fact f ON f.node = c.node AND f.id = c.fact
     WHERE c.number > $1 AND c.number <= $2 AND f.source = 'core'
       AND (f.body->>'op' IN ('node.end', 'node.unend') OR (f.body->>'op' IN ('link.add', 'link.remove') AND f.body->>'kind' IN ('6', '110'))))
  SELECT ARRAY(SELECT n.node FROM news n WHERE NOT n.itself
               UNION SELECT l.src FROM news n JOIN public.link l ON l.dst = n.node AND l.kind = 6 WHERE n.itself) $$;
