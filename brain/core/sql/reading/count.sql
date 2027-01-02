-- How many, and how much together: counted when it is asked, never kept. It counts only what the caller could read one by one.
SET ROLE core_owner;

-- * How many Nodes, or how much together: by steps of time, and by the values of one or two fields. What the arguments mean: README.md.
-- It counts what core_find finds for the same question, and looks at so many of them as the Setting find_sort_most says: `partial` when there were more.
CREATE FUNCTION core_tally(cond jsonb, by text[], bucket jsonb, of text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE every text := bucket->>'every'; since timestamp; before timestamp; steps timestamp[] := '{infinity}'; found uuid[]; partial boolean; answer jsonb; cells bigint;
        steps_most int := public.core_number('count_steps_most')::int; groups_most int := public.core_number('count_groups_most')::int; cells_most int := public.core_number('count_cells_most')::int;
        nothing jsonb := '{"n": 0}'::jsonb || CASE WHEN of IS NULL THEN '{}'::jsonb ELSE '{"value": "0"}' END;
BEGIN
  IF bucket IS NOT NULL THEN
    since := (bucket->>'from')::timestamptz AT TIME ZONE 'UTC'; before := (bucket->>'to')::timestamptz AT TIME ZONE 'UTC';
    steps := ARRAY(SELECT s FROM generate_series(date_trunc(every, since), before - interval '1 microsecond', ('1 ' || every)::interval) s LIMIT steps_most + 1);
    IF cardinality(steps) > steps_most THEN RAISE EXCEPTION 'more than % steps of time', steps_most USING ERRCODE = '54000'; END IF;
  END IF;
  SELECT f.nodes, f.partial INTO found, partial FROM public.core_find_for_tally(cond) f;

  -- each Node is counted under the step of its time (`infinity` where time is not asked), in the whole (0) and in its group (1 and up; those past the
  -- Setting fold into one more)
  WITH node AS MATERIALIZED (
    SELECT t.record, CASE WHEN bucket IS NULL THEN 'infinity' ELSE date_trunc(every, to_timestamp(t.time) AT TIME ZONE 'UTC') END AS step
      FROM (SELECT r.record, CASE WHEN bucket IS NOT NULL THEN public.core_time_said(r.record #> public.core_path(bucket->>'time')) END AS time
              FROM (SELECT public.core_json(n.body) AS record FROM public.core_access(found) a JOIN public.node n ON n.id = a.id OFFSET 0) r OFFSET 0) t
     WHERE bucket IS NULL OR (t.time >= extract(epoch FROM since) AND t.time < extract(epoch FROM before))),
  valued AS (
    SELECT n.step, CASE jsonb_typeof(n.record #> public.core_path(of)) WHEN 'number' THEN (n.record #> public.core_path(of))::numeric END AS number,
           CASE WHEN by IS NOT NULL THEN ARRAY(SELECT n.record #>> public.core_path(b.field) FROM unnest(by) WITH ORDINALITY b(field, nth) ORDER BY b.nth) END AS names
      FROM node n),
  sized AS (SELECT v.*, count(*) OVER (PARTITION BY v.step, v.names) AS size FROM valued v),
  ranked AS (                                                -- the greatest groups first, and those of one size by their names
    SELECT s.*, CASE WHEN by IS NOT NULL THEN dense_rank() OVER (PARTITION BY s.step ORDER BY s.size DESC, s.names COLLATE "C") END AS rank FROM sized s),
  line AS (
    SELECT r.step, g.group_nth, min(r.names) AS names, max(r.rank) AS last_rank,
           jsonb_build_object('n', count(*)) || CASE WHEN of IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('value', coalesce(sum(r.number), 0)::text) END AS told
      FROM ranked r, LATERAL (SELECT 0::bigint AS group_nth UNION ALL SELECT least(r.rank, groups_most + 1) WHERE by IS NOT NULL) g
     GROUP BY r.step, g.group_nth),
  grouped AS (
    SELECT l.step, coalesce(jsonb_agg(jsonb_build_object('values', to_jsonb(l.names)) || l.told ORDER BY l.group_nth) FILTER (WHERE l.group_nth <= groups_most), '[]') AS groups,
           (array_agg(jsonb_build_object('groups', l.last_rank - groups_most) || l.told) FILTER (WHERE l.group_nth > groups_most))[1] AS other
      FROM line l WHERE l.group_nth > 0 GROUP BY l.step)
  SELECT jsonb_build_object('counted', (SELECT count(*) FROM node), 'partial', partial,
           'buckets', (SELECT coalesce(jsonb_agg(jsonb_build_object('at', CASE WHEN bucket IS NOT NULL THEN public.core_time_text(s.step AT TIME ZONE 'UTC') END)
                                                 || coalesce(w.told, nothing)
                                                 || CASE WHEN by IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('groups', coalesce(g.groups, '[]')) END
                                                 || CASE WHEN g.other IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('other', g.other) END ORDER BY s.step), '[]')
                         FROM unnest(steps) s(step) LEFT JOIN line w ON w.step = s.step AND w.group_nth = 0 LEFT JOIN grouped g ON g.step = s.step))
         || CASE WHEN of IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('skipped', (SELECT count(*) FROM ranked r WHERE r.number IS NULL)) END,
         (SELECT count(*) FROM line)
    INTO answer, cells;
  IF by IS NOT NULL AND cells > cells_most THEN RAISE EXCEPTION 'more than % groups in all', cells_most USING ERRCODE = '54000'; END IF;
  RETURN answer;
END$$;

-- * record.<field>.<field> as the place in a text. NULL: the whole text.
CREATE FUNCTION core_path(field text) RETURNS text[] LANGUAGE sql IMMUTABLE AS $$ SELECT coalesce((string_to_array(field, '.'))[2:], '{}') $$;

-- ---- What only this file uses

-- The Nodes that core_find finds for {"kind", "words", "where", "within", "linked"}, page after page, until there are no more or so many were looked at. What is linked is
-- found once for all the pages.
CREATE FUNCTION core_find_for_tally(cond jsonb, OUT nodes uuid[], OUT partial boolean) LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE looks int := ceil(public.core_number('find_sort_most')::numeric / public.core_number('find_look_most')::numeric); page uuid[]; place jsonb; among uuid[];
BEGIN
  nodes := '{}';
  among := (SELECT l.among FROM public.core_linked(nullif(cond->'linked', 'null'), public.core_search_keys(NULL, NULL), public.core_number('links_look_most')::int) l);
  FOR look IN 1 .. looks LOOP
    SELECT coalesce(array_agg(f.id) FILTER (WHERE f.id IS NOT NULL), '{}'), (array_agg(f.place) FILTER (WHERE f.id IS NULL))[1] INTO page, place
      FROM public.core_find_among(among, cond->>'kind', cond->>'words', nullif(cond->'where', 'null'), (cond->>'within')::uuid, NULL, 'new', false, place,
                                  public.core_number('page_most')::int) f;
    nodes := nodes || page;
    EXIT WHEN place IS NULL;
  END LOOP;
  partial := place IS NOT NULL;
END$$;
