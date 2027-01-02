-- How long do things stay? For ever, unless the Package that describes a Kind says otherwise:
--   "keep": {"texts_days": 7}    a text before a change goes after 7 days
--           {"texts_last": 5}    the last 5 of them stay; with both, a text stays while either keeps it
--           {"ended_days": 30}   a Node goes 30 days after it ended
--           {"rests": {"field": "stage", "days": {"done": 14}}}      a Node that has said "done" there for 14 days ends by itself: a finished job, a closed question
--           {"unnamed": {"days": 1, "in": {"Mill": "picture"}}}     one that no Mill names in its field `picture` ends a day after it was written: a picture nobody
--                                  uses. While one is named it is never taken out, also when it ended
-- Each number may be a Setting of the same Package instead, {"setting": "pages.removed_kept"}: then whoever keeps the Group says how long. A shorter time holds from a day
-- after it was set, so that a slip can be put right.
-- It counts for what is in the Group where the Package is installed, and in every Group inside it; at "all", for everything. Where several say
-- something, the longest counts, and one that says nothing is the longest of all. The text a Node has now never goes. With an earlier text goes the Fact of that
-- change; who made the Node, its links, its names and its end stay.
--
-- The days are counted once a day. The Worker begins a round through all Nodes of the Kinds that say something, a stretch at each call (reading/reader-places.sql), so a thing goes at
-- the latest a day after its last one. Its place is {"day": when the round began, "kind", "seq": how far it got}; without a Kind the round is over.
SET ROLE core_owner;

-- * Goes on with the round of the day, by at most so many Nodes: ends what has rested, and takes out what is past its term. How many; as many as `most`: there is more. Of two
-- Workers at once each thing is taken by one.
CREATE FUNCTION core_let_go(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_must_be('worker'); today constant text := ((now() AT TIME ZONE 'UTC')::date)::text; place jsonb := coalesce((SELECT p.value FROM public.core_place_of(me, 'upkeep') p), '{}');
        k record; s record; after bigint; looked int := 0; taken int := 0;
BEGIN
  IF NOT place ? 'kind' THEN
    IF place->>'day' = today THEN RETURN 0; END IF;
    place := jsonb_build_object('day', today, 'kind', '', 'seq', 0);
  END IF;
  FOR k IN SELECT t.kind, t.said FROM public.core_kinds_that_go() t WHERE t.kind >= place->>'kind' ORDER BY t.kind LOOP
    after := CASE WHEN k.kind = place->>'kind' THEN (place->>'seq')::bigint ELSE 0 END;
    SELECT x.* INTO s FROM public.core_next_stretch(k.kind, after, most - looked) x;
    taken := taken + public.core_let_go_of(k.kind, k.said, after, s.upto, most - taken);
    looked := looked + s.many;
    IF taken >= most OR looked >= most THEN      -- when so much was taken, some may be left in this stretch: the same again
      PERFORM public.core_save_place(me, 'upkeep', NULL, NULL, place || jsonb_build_object('kind', k.kind, 'seq', CASE WHEN taken >= most THEN after ELSE s.upto END));
      RETURN most;
    END IF;
  END LOOP;
  PERFORM public.core_save_place(me, 'upkeep', NULL, NULL, jsonb_build_object('day', place->'day'));
  RETURN taken;
END$$;

-- * What such a term, each number said, would end and take out if the Kind said it at this Group. It takes nothing.
CREATE FUNCTION core_would_go(kind text, term jsonb, at_group uuid) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE said jsonb;
BEGIN
  IF public.core_term_wrong(term) IS NOT NULL THEN RAISE EXCEPTION '%', public.core_term_wrong(term) USING ERRCODE = '22023'; END IF;
  SELECT coalesce(jsonb_agg(jsonb_build_object('at', s.at_group, 'keep', s.keep)), '[]') || jsonb_build_object('at', core_would_go.at_group, 'keep', term)
    INTO said FROM public.core_terms() s WHERE s.kind = core_would_go.kind AND s.at_group <> core_would_go.at_group;
  RETURN (
    WITH p AS MATERIALIZED (SELECT x.node, x.whole FROM public.core_past_term(core_would_go.kind, said, 0, 9223372036854775807) x WHERE core_would_go.at_group = ANY (public.core_groups_over(x.node))),
         e AS MATERIALIZED (SELECT x.node FROM (SELECT r.node FROM public.core_rested(core_would_go.kind, said, 0, 9223372036854775807) r
                                                UNION SELECT u.node FROM public.core_unnamed(core_would_go.kind, said, 0, 9223372036854775807) u) x WHERE core_would_go.at_group = ANY (public.core_groups_over(x.node))),
         seen AS MATERIALIZED (SELECT a.id FROM public.core_access(ARRAY(SELECT p.node FROM p UNION SELECT e.node FROM e)) a)
    SELECT jsonb_build_object('texts', (SELECT count(*) FROM p JOIN seen s ON s.id = p.node WHERE NOT p.whole), 'nodes', (SELECT count(*) FROM p JOIN seen s ON s.id = p.node WHERE p.whole),
                              'ends', (SELECT count(*) FROM e JOIN seen s ON s.id = e.node)));
END$$;

-- ---- What is said

-- What is wrong with a term; NULL: nothing.
CREATE FUNCTION core_term_wrong(term jsonb) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE
    WHEN jsonb_typeof(term) IS DISTINCT FROM 'object' OR term - '{texts_days,texts_last,ended_days,rests,unnamed}'::text[] <> '{}' THEN 'keep is {texts_days, texts_last, ended_days, rests, unnamed}'
    WHEN EXISTS (SELECT 1 FROM jsonb_each((term - '{rests,unnamed}'::text[]) || CASE WHEN jsonb_typeof(term#>'{rests,days}') = 'object' THEN term#>'{rests,days}' ELSE '{}' END) t
                  WHERE NOT public.core_term_says(t.value)) THEN 'keep: each number is whole, from 1 up, or {"setting": "<package>.<key>"}'
    WHEN term ? 'rests' AND (jsonb_typeof(term#>'{rests,field}') IS DISTINCT FROM 'string' OR jsonb_typeof(term#>'{rests,days}') IS DISTINCT FROM 'object' OR term#>'{rests,days}' = '{}')
      THEN 'keep.rests is {field, days: {value: days}}'
    WHEN term ? 'unnamed' AND (public.core_term_says(term#>'{unnamed,days}') IS NOT TRUE OR jsonb_typeof(term#>'{unnamed,in}') IS DISTINCT FROM 'object' OR term#>'{unnamed,in}' = '{}'
                               OR jsonb_path_exists(term, '$.unnamed.in.* ? (@.type() != "string")')) THEN 'keep.unnamed is {days, in: {Kind: field}}' END $$;

-- A number, or the Setting that says it.
CREATE FUNCTION core_term_says(v jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE jsonb_typeof(v) WHEN 'object' THEN coalesce(v->>'setting' ~ '^[a-z][a-z0-9]{0,39}[.][a-z][a-z0-9_]{0,63}$', false) AND v - 'setting' = '{}' ELSE public.core_term_number(v) IS NOT NULL END $$;

-- The places in a term where a Setting stands, and its key.
CREATE FUNCTION core_term_settings(term jsonb) RETURNS TABLE (path text[], key text) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT p.path, p.v->>'setting' FROM (SELECT ARRAY[e.key] AS path, e.value AS v FROM jsonb_each(CASE WHEN jsonb_typeof(term) = 'object' THEN term - '{rests,unnamed}'::text[] END) e
                                       UNION ALL SELECT ARRAY['rests', 'days', e.key], e.value FROM jsonb_each(CASE WHEN jsonb_typeof(term#>'{rests,days}') = 'object' THEN term#>'{rests,days}' END) e
                                       UNION ALL SELECT '{unnamed,days}', term#>'{unnamed,days}') p WHERE jsonb_typeof(p.v) = 'object' AND p.v ? 'setting' $$;

-- The term with each of its numbers, as they hold at this Group. `sent`: the Settings that an install brings, by key. When one is not to be had the term says nothing, and
-- all stays: without one of its numbers it could be a shorter one.
CREATE FUNCTION core_term_said(term jsonb, at_group uuid, sent jsonb DEFAULT '{}') RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE p record; form public.core_setting_form; many bigint; said jsonb := coalesce(term, '{}');
BEGIN
  FOR p IN SELECT * FROM public.core_term_settings(term) LOOP
    IF sent ? p.key THEN form := public.core_setting_said(p.key, sent->p.key); ELSE SELECT b.* INTO form FROM public.core_settings_brought(at_group, p.key) b; END IF;
    many := CASE WHEN form.key IS NOT NULL AND form.type = 'number' THEN public.core_longest_of_a_day(form, at_group) END;
    IF coalesce(many, 0) < 1 THEN RETURN '{}'; END IF;
    said := jsonb_set(said, p.path, to_jsonb(least(many, 999999999)));
  END LOOP;
  RETURN said;
END$$;

-- The greatest number this Setting had here since this time yesterday; the usual one counts for as long as nobody had set one.
CREATE FUNCTION core_longest_of_a_day(form public.core_setting_form, at_group uuid) RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH said AS MATERIALIZED (SELECT f.id, f.at < now() - interval '1 day' AS old, f.body->'value' AS v FROM public.fact f
                              WHERE f.node = $2 AND f.source = 'setting' AND f.body->>'key' = ($1).key AND (NOT f.body ? 'value' OR public.core_setting_fits($1, f.body->'value'))),
       held AS (SELECT s.v FROM said s WHERE s.id >= coalesce((SELECT max(o.id) FROM said o WHERE o.old), 0))
  SELECT greatest((SELECT max((h.v #>> '{}')::bigint) FROM held h),
                  CASE WHEN NOT EXISTS (SELECT 1 FROM said s WHERE s.old) OR EXISTS (SELECT 1 FROM held h WHERE h.v IS NULL) THEN (($1).usual #>> '{}')::bigint END) $$;

-- Of every Kind in force, at its Group. Where it says that the unnamed end, and a place it looks in is no field of a Kind in force, none ends and none is taken out: by a
-- wrong name all of them would seem to be named nowhere.
CREATE FUNCTION core_terms() RETURNS TABLE (kind text, at_group uuid, keep jsonb) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT d.name, d.at_group, public.core_term_said(d.form->'keep', d.at_group) - CASE WHEN EXISTS (
           SELECT 1 FROM jsonb_each_text(d.form#>'{keep,unnamed,in}') p WHERE NOT EXISTS (
             SELECT 1 FROM public.core_kinds_declared() o WHERE o.name = p.key AND NOT o.read_only AND p.value = ANY (public.core_form_fields(o.form)))) THEN '{unnamed,ended_days}'::text[] ELSE '{}' END
    FROM public.core_kinds_declared() d WHERE NOT d.read_only
  UNION ALL SELECT 'Waiting', public.core_all_group(), jsonb_build_object('ended_days', public.core_number('asked_keep_days')) $$;      -- the core's own: a question for a yes that is answered, or came too late

-- The Kinds a round goes through, with all that is said for each: [{"at": <Group>, "keep"}]. None is said for a Kind that went and whose Nodes go after some days.
CREATE FUNCTION core_kinds_that_go() RETURNS TABLE (kind text, said jsonb) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(t.kind, l.kind), coalesce(t.said, '[]')
    FROM (SELECT s.kind, jsonb_agg(jsonb_build_object('at', s.at_group, 'keep', s.keep)) AS said FROM public.core_terms() s GROUP BY s.kind HAVING bool_or(s.keep <> '{}')) t
    FULL JOIN (SELECT DISTINCT d.kind FROM public.core_left_to_go() d) l ON l.kind = t.kind $$;

-- One number of a term: a hundred years at most, for time ends somewhere in the database.
CREATE FUNCTION core_term_number(v jsonb) RETURNS int LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN jsonb_typeof(v) = 'number' AND v #>> '{}' ~ '^[1-9][0-9]{0,8}$' THEN least((v #>> '{}')::int, 36500) END $$;

-- The term for one Node, of all that is said for its Kind: [{"at": <Group>, "keep"}].
CREATE FUNCTION core_term_for(node uuid, said jsonb) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT jsonb_object_agg(t.name, t.longest) FROM (
    SELECT u.name, max(public.core_term_number(s->'keep'->u.name)) AS longest FROM jsonb_array_elements($2) s, unnest('{texts_days,texts_last,ended_days}'::text[]) u(name)
     WHERE (s->>'at')::uuid = ANY (public.core_groups_over($1)) GROUP BY u.name HAVING bool_and(public.core_term_number(s->'keep'->u.name) IS NOT NULL)) t $$;

-- ---- What is over

-- What of this stretch of a Kind rested or is past its term, at most so many; how many there were.
CREATE FUNCTION core_let_go_of(kind text, said jsonb, after bigint, upto bigint, most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; n int := 0;
BEGIN
  FOR d IN SELECT r.node, NULL::bigint AS fact, 'ends' AS what FROM public.core_rested(kind, said, after, upto) r
           UNION ALL SELECT u.node, NULL::bigint, 'unnamed' FROM public.core_unnamed(kind, said, after, upto) u
           UNION ALL SELECT x.node, x.fact, 'node' FROM public.core_left_past_term(kind, after, upto) x
           UNION ALL SELECT p.node, p.fact, CASE WHEN p.whole THEN 'node' ELSE 'text' END FROM public.core_past_term(kind, said, after, upto) p LIMIT most LOOP
    IF n = 0 THEN PERFORM public.core_lock_first('[{"kind": 5, "ends": true}]', true); END IF;      -- the lock of filings, before any row is held
    n := n + 1;
    IF d.what IN ('ends', 'unnamed') THEN PERFORM public.core_end_do(d.node, CASE d.what WHEN 'ends' THEN 'rested' ELSE 'unnamed' END); CONTINUE; END IF;
    IF d.what = 'node' THEN
      PERFORM 1 FROM public.node v WHERE v.id = d.node AND v.ended = d.fact FOR UPDATE SKIP LOCKED;
      CONTINUE WHEN NOT FOUND;                                                -- somebody is at it: the next round. Or it was brought back meanwhile
      PERFORM public.core_take_away(ARRAY[d.node]);
    ELSE
      PERFORM public.core_mark('erase');                                      -- the guard of Facts lets this through, as an erase
      DELETE FROM public.fact f WHERE f.node = d.node AND f.id = d.fact;
      PERFORM public.core_unmark('erase');
    END IF;
  END LOOP;
  RETURN n;
END$$;

-- What others lie in, and whoever is named as having written something stays, however long ago it ended. A Group and an Account have no term at all, for no Package describes
-- those Kinds (kinds.sql).
CREATE FUNCTION core_still_needed(node uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = $1 AND l.kind IN (5, 110)) OR EXISTS (SELECT 1 FROM public.link l WHERE l.by = $1)
      OR EXISTS (SELECT 1 FROM public.fact f WHERE f.by = $1) OR EXISTS (SELECT 1 FROM public.node n WHERE n.by = $1) OR EXISTS (SELECT 1 FROM public.node n WHERE n.owner = $1) $$;

-- Of one Kind, in this stretch: the Fact of a change, with its text; or (`whole`) a Node, with the Fact that ended it.
CREATE FUNCTION core_past_term(kind text, said jsonb, after bigint, upto bigint) RETURNS TABLE (node uuid, fact bigint, whole boolean) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH only_all AS (SELECT bool_and(s->>'at' = public.core_all_group()::text) AS yes FROM jsonb_array_elements($2) s),      -- the usual case: one term for every Node of the Kind
       one AS MATERIALIZED (SELECT public.core_term_for(public.core_all_group(), $2) AS term FROM only_all WHERE yes),
       n AS (SELECT v.id, v.ended, CASE WHEN (SELECT yes FROM only_all) THEN (SELECT term FROM one) ELSE public.core_term_for(v.id, $2) END AS term FROM public.node v
              WHERE v.kind = $1 AND v.seq > $3 AND v.seq <= $4)
  SELECT n.id, f.id, true FROM n JOIN public.fact f ON f.node = n.id AND f.id = n.ended
   WHERE f.at < now() - make_interval(days => (n.term->>'ended_days')::int) AND NOT public.core_still_needed(n.id)
     AND (NOT $2 @? '$[*].keep.unnamed' OR n.id IN (SELECT x.node FROM public.core_not_named($1, $2, $3, $4) x))
  UNION ALL
  SELECT n.id, f.id, false FROM n CROSS JOIN LATERAL (
      SELECT e.id, e.at, row_number() OVER (ORDER BY e.id DESC) AS nth FROM public.fact e WHERE e.node = n.id AND e.source = 'core' AND e.body->>'op' = 'node.edit') f
   WHERE n.term ?| '{texts_days,texts_last}'
     AND (NOT n.term ? 'texts_days' OR f.at < now() - make_interval(days => (n.term->>'texts_days')::int))
     AND (NOT n.term ? 'texts_last' OR f.nth > (n.term->>'texts_last')::int) $$;

-- The living Nodes that say something at which they rest, and were not written since, past all the days that are said for them. A Group whose Package says nothing about resting keeps them.
CREATE FUNCTION core_rested(kind text, said jsonb, after bigint, upto bigint) RETURNS TABLE (node uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  SELECT n.id FROM public.node n CROSS JOIN LATERAL (SELECT public.core_json(n.body) AS body) b
   WHERE $2 @? '$[*].keep.rests' AND n.kind = $1 AND n.seq > $3 AND n.seq <= $4 AND n.ended IS NULL
     AND (SELECT bool_and(coalesce(n.at < now() - make_interval(days => public.core_term_number(s#>'{keep,rests,days}'->(b.body->>(s->'keep'->'rests'->>'field')))), false))
            FROM jsonb_array_elements($2) s WHERE (s->>'at')::uuid = ANY (public.core_groups_over(n.id)))
     AND NOT public.core_is_account(n.id) $$;

-- The living Nodes that no other names where the Kind says it is looked for, and were not written since, past all the days that are said for them.
CREATE FUNCTION core_unnamed(kind text, said jsonb, after bigint, upto bigint) RETURNS TABLE (node uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  SELECT n.id FROM public.core_not_named($1, $2, $3, $4) x JOIN public.node n ON n.id = x.node AND n.ended IS NULL
   WHERE $2 @? '$[*].keep.unnamed'
     AND (SELECT bool_and(coalesce(n.at < now() - make_interval(days => public.core_term_number(s#>'{keep,unnamed,days}')), false))
            FROM jsonb_array_elements($2) s WHERE (s->>'at')::uuid = ANY (public.core_groups_over(n.id)))
     AND NOT public.core_is_account(n.id) $$;

-- Those of this stretch whose id stands in no Node that is there, ended ones too, at the places that are said. The index of words knows a field with its value
-- (tables/search-words.sql), so only the Nodes that name one of these are read. Those that nobody may find are in no index: they are looked through when one is left that seems unnamed.
CREATE FUNCTION core_not_named(kind text, said jsonb, after bigint, upto bigint) RETURNS TABLE (node uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH place AS MATERIALIZED (SELECT DISTINCT p.key AS kind, p.value AS field FROM jsonb_array_elements($2) s CROSS JOIN LATERAL jsonb_each_text(s#>'{keep,unnamed,in}') p),
       n AS MATERIALIZED (SELECT x.id FROM public.node x WHERE x.kind = $1 AND x.seq > $3 AND x.seq <= $4 AND EXISTS (SELECT 1 FROM place)),
       words AS MATERIALIZED (SELECT array_agg(public.core_word_of(p.field, to_jsonb(n.id::text))) AS list FROM n CROSS JOIN (SELECT DISTINCT field FROM place) p),
       named AS MATERIALIZED (SELECT DISTINCT public.core_json(v.body)->>p.field AS id FROM public.node v JOIN place p ON p.kind = v.kind
                               WHERE v.holders <> '{}' AND public.core_words_of(v.body) && (SELECT w.list FROM words w)),
       seem AS MATERIALIZED (SELECT n.id FROM n WHERE NOT EXISTS (SELECT 1 FROM named x WHERE x.id = n.id::text)),
       hidden AS MATERIALIZED (SELECT DISTINCT public.core_json(v.body)->>p.field AS id FROM place p JOIN public.node v ON v.kind = p.kind AND v.holders = '{}' WHERE EXISTS (SELECT 1 FROM seem))
  SELECT s.id FROM seem s WHERE NOT EXISTS (SELECT 1 FROM hidden h WHERE h.id = s.id::text) $$;
