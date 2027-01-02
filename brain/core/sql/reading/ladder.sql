-- How much hangs on each step of a ladder, all below it counted in: of Places the people, the companies and the open deals, for the whole page by one question.
--
-- A ladder is Nodes of one Kind, each tied to the one above it by one link: Turku lies in Finland, Finland in Europe. It is gone from the other end than a search by
-- links: first what is counted, then along its ways to the steps, then from each step up. So a Node counts once on a step, however many ways lead there, and once on each
-- above: who lives in Turku and works in Oulu is one in Finland. With `under` it is first gone the other way, from that step down to whoever may hang there, and only these
-- are counted: a city with a few people is quick in a Brain with a hundred thousand.
--   counted   what core_find would find, and all of it: with more than the Setting ladder_count_most it is refused, for a part would pass for the whole
--   a way     goes on only from what the caller sees now and what has not ended, by their own links (own-links.sql), and is refused past ladder_count_most
SET ROLE core_owner;

-- * The steps on which something hangs, and all above them. What is asked and answered: README.md.
CREATE FUNCTION core_tally_ladder(ladder jsonb, counts jsonb) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE keys uuid[]; one record; way jsonb; led record; counted uuid[]; seen uuid[] := '{}'; the_kind text := ladder->>'kind'; under uuid := (ladder->>'under')::uuid; down record; among uuid[];
        nths int[] := '{}'; whose uuid[] := '{}'; ends uuid[] := '{}'; steps uuid[]; lows uuid[]; highs uuid[]; answer jsonb; cells bigint; till int[] := '{0}';
        cells_most int := public.core_number('count_cells_most')::int; look_most int := public.core_number('ladder_count_most')::int;
BEGIN
  PERFORM public.core_no_guest_by_links();
  keys := public.core_search_keys(NULL, NULL);
  IF under IS NOT NULL THEN SELECT d.* INTO down FROM public.core_ladder_down(under, (ladder->>'link')::smallint, the_kind, keys, look_most) d; END IF;
  -- first all that is counted: a company that is counted itself is then no more asked about where people work at it
  FOR one IN SELECT c.value AS said FROM jsonb_array_elements(counts) WITH ORDINALITY c(value, nth) ORDER BY c.nth LOOP
    IF under IS NOT NULL THEN among := public.core_ladder_among(down.steps, one.said->'any', keys, look_most, down.kept, down.ones, down.ends); END IF;
    seen := seen || public.core_find_all(one.said->'where', among, keys, seen, look_most);
    till := till || cardinality(seen);
  END LOOP;
  FOR one IN SELECT c.value AS said, c.nth::int AS nth FROM jsonb_array_elements(counts) WITH ORDINALITY c(value, nth) ORDER BY c.nth LOOP
    counted := seen[till[one.nth] + 1 : till[one.nth + 1]];
    FOR way IN SELECT w.value FROM jsonb_array_elements(one.said->'any') w(value) LOOP
      SELECT a.whose, a.ends, a.passed INTO led FROM public.core_forth_along(counted, way, the_kind, keys, seen, look_most) a;
      nths := nths || array_fill(one.nth, ARRAY[cardinality(led.ends)]); whose := whose || led.whose; ends := ends || led.ends;
      seen := seen || led.passed;
    END LOOP;
  END LOOP;
  SELECT u.steps, u.lows, u.highs INTO steps, lows, highs
    FROM public.core_ladder_up(ARRAY(SELECT DISTINCT e FROM unnest(ends) e), (ladder->>'link')::smallint, the_kind, keys, look_most) u;

  SELECT t.answer, t.cells INTO answer, cells FROM public.core_ladder_told(ladder, counts, nths, whose, ends, steps, lows, highs) t;
  IF cells > cells_most THEN RAISE EXCEPTION 'more than % groups in all', cells_most USING ERRCODE = '54000'; END IF;
  RETURN answer;
END$$;

-- ---- What only this file uses

-- What was gathered, put together: `whose[i]` of the count `nths[i]` hangs on `ends[i]`; `lows[i]` lies in `highs[i]`. cells: how many groups there are.
CREATE FUNCTION core_ladder_told(ladder jsonb, counts jsonb, nths int[], whose uuid[], ends uuid[], steps uuid[], lows uuid[], highs uuid[], OUT answer jsonb, OUT cells bigint)
LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_custom_plan AS $$
#variable_conflict use_variable
DECLARE under uuid := (ladder->>'under')::uuid;
BEGIN
  WITH RECURSIVE edge AS MATERIALIZED (SELECT * FROM unnest(lows, highs) e(low, high)),
  up(step, above) AS (SELECT s, s FROM unnest(steps) s UNION SELECT up.step, edge.high FROM up JOIN edge ON edge.low = up.above),       -- UNION: a circle ends where it began
  shown AS MATERIALIZED (SELECT up.step AS id FROM up WHERE up.above = coalesce(under, up.step)),
  -- Whoever hangs on the same steps is counted together, and each such set of steps once on each step above: so a Node counts once there.
  hung AS MATERIALIZED (SELECT d.nth, d.who, array_agg(DISTINCT d.step ORDER BY d.step) AS at FROM unnest(nths, whose, ends) d(nth, who, step) GROUP BY d.nth, d.who),
  over AS MATERIALIZED (
    SELECT DISTINCT h.at, up.above FROM (SELECT DISTINCT h.at FROM hung h) h CROSS JOIN LATERAL unnest(h.at) a(step) JOIN up ON up.step = a.step
     WHERE under IS NULL OR up.above IN (SELECT s.id FROM shown s)),
  sums AS (SELECT h.nth, o.above, sum(h.n) AS n FROM (SELECT h.nth, h.at, count(*) AS n FROM hung h GROUP BY h.nth, h.at) h JOIN over o ON o.at = h.at GROUP BY h.nth, o.above),
  parted AS MATERIALIZED (
    SELECT c.nth, public.core_path(c.value->>'of') AS field FROM jsonb_array_elements(counts) WITH ORDINALITY c(value, nth) WHERE c.value->>'of' IS NOT NULL OR c.value->>'by' IS NOT NULL),
  named AS MATERIALIZED (
    SELECT c.nth, b.place, public.core_path(b.field) AS field FROM jsonb_array_elements(counts) WITH ORDINALITY c(value, nth), jsonb_array_elements_text(nullif(c.value->'by', 'null')) WITH ORDINALITY b(field, place)),
  valued AS (
    SELECT r.nth, r.at, r.field, CASE jsonb_typeof(r.record #> r.field) WHEN 'number' THEN (r.record #> r.field)::numeric END AS number,
           ARRAY(SELECT r.record #>> b.field FROM named b WHERE b.nth = r.nth ORDER BY b.place) AS names
      FROM (SELECT h.nth, h.at, p.field, public.core_json(n.body) AS record FROM parted p JOIN hung h ON h.nth = p.nth JOIN public.node n ON n.id = h.who
             WHERE h.at IN (SELECT o.at FROM over o) OFFSET 0) r),
  line AS MATERIALIZED (
    SELECT v.nth, o.above, v.names, sum(v.n) AS n, CASE WHEN v.field IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('value', sum(v.value)::text) END AS sum
      FROM (SELECT v.nth, v.at, v.names, v.field, count(*) AS n, coalesce(sum(v.number), 0) AS value FROM valued v GROUP BY v.nth, v.at, v.names, v.field) v
      JOIN over o ON o.at = v.at GROUP BY v.nth, o.above, v.names, v.field),
  grouped AS (
    SELECT l.nth, l.above, jsonb_agg(jsonb_build_object('values', to_jsonb(l.names), 'n', l.n) || l.sum ORDER BY l.n DESC, l.names COLLATE "C") AS groups
      FROM line l GROUP BY l.nth, l.above),
  told AS (
    SELECT s.id, jsonb_agg(coalesce(c.n, 0) ORDER BY k) AS n, jsonb_agg(CASE WHEN p.nth IS NOT NULL THEN coalesce(g.groups, '[]') END ORDER BY k) AS groups
      FROM shown s CROSS JOIN generate_series(1, jsonb_array_length(counts)) k LEFT JOIN sums c ON c.nth = k AND c.above = s.id
           LEFT JOIN parted p ON p.nth = k LEFT JOIN grouped g ON g.nth = k AND g.above = s.id
     GROUP BY s.id)
  SELECT jsonb_build_object('steps', coalesce(jsonb_agg(jsonb_build_object('id', t.id, 'n', t.n, 'groups', t.groups,
           'up', coalesce(r.above, '[]'),
           'body', (SELECT coalesce(jsonb_object_agg(f.key, f.value), '{}') FROM jsonb_each(public.core_json(n.body)) f WHERE (ladder->'fields') ? f.key)) ORDER BY t.id), '[]')),
         (SELECT count(*) FROM line)
    INTO answer, cells FROM told t JOIN public.node n ON n.id = t.id
         LEFT JOIN (SELECT e.low, jsonb_agg(e.high ORDER BY e.high) AS above FROM edge e WHERE under IS NULL OR e.high IN (SELECT s.id FROM shown s) GROUP BY e.low) r ON r.low = t.id;
END$$;

-- All Nodes of a question {"kind", "words", "where", "within"}, in no order, or none of them: more than may be counted by one question is refused.
-- among: of these alone. seen: what this question found to be seen already.
CREATE FUNCTION core_find_all(cond jsonb, among uuid[], keys uuid[], seen uuid[], most int) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE kind text := cond->>'kind'; holds jsonb := nullif(cond->'where', 'null'); within uuid := (cond->>'within')::uuid;
        words record; there uuid[]; fits int[]; unsure uuid[];
BEGIN
  IF within IS NOT NULL THEN keys := public.core_search_keys(within, NULL); END IF;
  SELECT * INTO words FROM public.core_words_asked(kind, cond->>'words', holds);
  IF cardinality(keys) = 0 OR NOT words.possible THEN RETURN '{}'; END IF;
  there := ARRAY(SELECT c.node FROM public.core_candidates(keys, within, among,
                   coalesce(words.must, CASE WHEN among IS NULL AND words.anyof IS NULL AND kind IS NOT NULL THEN ARRAY[public.core_word_of('kind', to_jsonb(kind))] END), words.anyof, NULL, true, most + 1) c);
  IF cardinality(there) > most THEN RAISE EXCEPTION 'more than % Nodes to count: ask for fewer', most USING ERRCODE = '54000'; END IF;
  IF holds IS NULL AND within IS NULL THEN                   -- no text has to be read
    unsure := ARRAY(SELECT t FROM unnest(there) t EXCEPT SELECT s FROM unnest(seen) s);
    unsure := ARRAY(SELECT a.id FROM public.core_access(unsure) a) || ARRAY(SELECT t FROM unnest(there) t INTERSECT SELECT s FROM unnest(seen) s);
    RETURN ARRAY(SELECT n.id FROM public.node n WHERE n.id = ANY (unsure) AND n.ended IS NULL AND (kind IS NULL OR n.kind = kind));
  END IF;
  fits := public.core_judge(there, kind, holds, within, NULL, false, cardinality(there));      -- by itself: inside the next line the planner would work it out once more
  RETURN ARRAY(SELECT there[j] FROM unnest(fits) j);
END$$;

-- One way, gone from what is counted to the steps: `whose` came to which of `ends`, each pair once. passed: all that lies on it, the steps too. seen: what this question
-- found to be seen already.
CREATE FUNCTION core_forth_along(counted uuid[], way jsonb, the_kind text, keys uuid[], seen uuid[], look_most int, OUT whose uuid[], OUT ends uuid[], OUT passed uuid[]) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE hop record; reached uuid[]; unsure uuid[];
BEGIN
  whose := counted; ends := counted; passed := '{}';
  FOR hop IN SELECT (s.value->>'kind')::smallint AS kind, s.value->>'way' IS DISTINCT FROM 'in' AS outward, CASE WHEN s.nth = jsonb_array_length(way) THEN the_kind ELSE s.value->>'of_kind' END AS of_kind, s.nth
               FROM jsonb_array_elements(way) WITH ORDINALITY s(value, nth) ORDER BY s.nth LOOP
    EXIT WHEN cardinality(ends) = 0;
    IF hop.nth = 1 THEN                                      -- from each to itself
      SELECT coalesce(array_agg(l.node), '{}'), coalesce(array_agg(l.other), '{}') INTO whose, ends FROM public.core_own_links(counted, hop.kind, hop.outward, keys) l;
    ELSE
      reached := ARRAY(SELECT DISTINCT e FROM unnest(ends) e);
      SELECT coalesce(array_agg(p.who), '{}'), coalesce(array_agg(p.other), '{}') INTO whose, ends
        FROM (SELECT DISTINCT f.who, l.other FROM unnest(whose, ends) f(who, id) JOIN public.core_own_links(reached, hop.kind, hop.outward, keys) l ON l.node = f.id) p;
    END IF;
    reached := ARRAY(SELECT DISTINCT e FROM unnest(ends) e);
    PERFORM public.core_not_too_linked(reached, look_most);
    unsure := ARRAY(SELECT r FROM unnest(reached) r EXCEPT SELECT s FROM unnest(seen) s);
    unsure := ARRAY(SELECT u FROM unnest(unsure) u EXCEPT SELECT a.id FROM public.core_access(unsure) a);            -- these are not seen
    IF unsure <> '{}' THEN reached := ARRAY(SELECT r FROM unnest(reached) r EXCEPT SELECT u FROM unnest(unsure) u); END IF;
    reached := ARRAY(SELECT n.id FROM unnest(reached) r(id) JOIN public.node n ON n.id = r.id WHERE n.ended IS NULL AND (hop.of_kind IS NULL OR n.kind = hop.of_kind));
    seen := seen || reached;
    passed := passed || reached;
    SELECT coalesce(array_agg(f.who), '{}'), coalesce(array_agg(f.id), '{}') INTO whose, ends FROM unnest(whose, ends) f(who, id) JOIN unnest(reached) r(id) ON r.id = f.id;
  END LOOP;
END$$;

-- This step and all below it. kept, ones, ends: core_hop_back (own-links.sql); whoever hangs on these steps is mostly tied to them by the same kind of link.
CREATE FUNCTION core_ladder_down(under uuid, link smallint, the_kind text, keys uuid[], look_most int, OUT steps uuid[], OUT kept smallint, OUT ones uuid[], OUT ends uuid[]) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE here uuid[] := ARRAY[under];
BEGIN
  steps := '{}';
  LOOP
    here := ARRAY(SELECT n.id FROM public.node n WHERE n.id = ANY (here) AND n.kind = the_kind AND n.ended IS NULL);
    here := ARRAY(SELECT a.id FROM public.core_access(here) a);
    EXIT WHEN cardinality(here) = 0;
    steps := steps || here;
    PERFORM public.core_not_too_linked(steps, look_most);
    SELECT h.kept, h.ones, h.ends, h.tied INTO kept, ones, ends, here FROM public.core_hop_back(here, link, keys, kept, ones, ends) h;
    here := ARRAY(SELECT unnest(here) EXCEPT SELECT s FROM unnest(steps) s);       -- so nobody goes in a circle
  END LOOP;
END$$;

-- Whoever may hang on these steps by one of these ways. Whether they do is looked at when they are counted.
CREATE FUNCTION core_ladder_among(down uuid[], ways jsonb, keys uuid[], look_most int, kept smallint, ones uuid[], ends uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
BEGIN
  RETURN (SELECT l.among FROM public.core_linked(jsonb_build_array(jsonb_build_object('any', (
    SELECT jsonb_agg(jsonb_build_object('to', to_jsonb(down), 'steps', (
             SELECT jsonb_agg('{"way": "out"}' || CASE WHEN s.nth = jsonb_array_length(w.value) THEN s.value - 'of_kind' ELSE s.value END || '{"upto": 1}' ORDER BY s.nth)
               FROM jsonb_array_elements(w.value) WITH ORDINALITY s(value, nth))))
      FROM jsonb_array_elements(ways) w(value)))), keys, look_most, kept, ones, ends) l);
END$$;

-- These steps and all above them, and what lies right in what: `lows[i]` in `highs[i]`. The Setting ladder_count_most bounds it too.
CREATE FUNCTION core_ladder_up(begin_at uuid[], link smallint, the_kind text, keys uuid[], look_most int, OUT steps uuid[], OUT lows uuid[], OUT highs uuid[]) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE here uuid[] := begin_at; led record; above uuid[];
BEGIN
  steps := begin_at; lows := '{}'; highs := '{}';
  WHILE cardinality(here) > 0 LOOP
    SELECT coalesce(array_agg(l.node), '{}') AS low, coalesce(array_agg(l.other), '{}') AS high INTO led FROM public.core_own_links(here, link, true, keys) l;
    above := ARRAY(SELECT n.id FROM public.core_access(led.high) a JOIN public.node n ON n.id = a.id WHERE n.ended IS NULL AND n.kind = the_kind);
    SELECT lows || coalesce(array_agg(e.low), '{}'), highs || coalesce(array_agg(e.high), '{}') INTO lows, highs
      FROM unnest(led.low, led.high) e(low, high) JOIN unnest(above) a(id) ON a.id = e.high;
    here := ARRAY(SELECT a FROM unnest(above) a EXCEPT SELECT s FROM unnest(steps) s);           -- so nobody goes in a circle
    steps := steps || here;
    PERFORM public.core_not_too_linked(steps, look_most);
  END LOOP;
END$$;
