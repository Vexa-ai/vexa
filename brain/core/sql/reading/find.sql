-- Search: the Nodes of a question that the caller sees now, in the order they asked for, page by page.
--
-- First the candidates, by one of three ways, and then each is judged:
--   by its place   a Kind and nothing else to go by: its Nodes from the front of the order, a stretch at a time, those under the caller's own keys picked out
--   by the index   words, or a field with a value: node_find gives the Nodes that have them all under the caller's keys
--   by its links   what leads to a Node that was named: the links are gone along backwards, among what is the caller's own (own-links.sql). Words and values are then
--                  asked of these alone
--   judged         seen now (core_access), not ended, in the Group or Collection asked for, and passing the whole condition
-- The keys of a caller are the Groups in which they have a Right. The index knows a Node by the Groups it is in (holders.sql).
-- A program looks under its own keys, never under its person's. A guest of a Site looks among what is in it (site.sql), and under nobody's keys.
-- One file, longer than most: the three ways take the same candidates on to the same judging, and a page that begins by one goes on by it.
SET ROLE core_owner;

-- * The Nodes of a question, a page of them, and a last line that says where the next page begins. What each argument means: README.md.
CREATE FUNCTION core_find(kind text, words text, cond jsonb, within uuid, right_of uuid, sorted_by text, ended boolean, after jsonb, most int,
                          linked jsonb DEFAULT NULL)
RETURNS TABLE (id uuid, place jsonb) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE among uuid[];
BEGIN
  among := (SELECT l.among FROM public.core_linked(linked, CASE WHEN linked IS NOT NULL THEN public.core_search_keys(NULL, NULL) END,
                                                                   public.core_number('links_look_most')::int) l);
  RETURN QUERY SELECT f.id, f.place FROM public.core_find_among(among, core_find.kind, words, cond, within, right_of, sorted_by, ended, after, most) f;
END$$;

-- The same, when what is linked was found already: `among` these alone; NULL: among all. A count asks for page after page of one question (count.sql).
CREATE FUNCTION core_find_among(among uuid[], kind text, words text, cond jsonb, within uuid, right_of uuid, sorted_by text, ended boolean, after jsonb, most int)
RETURNS TABLE (id uuid, place jsonb) LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE by_what text := ltrim(coalesce(sorted_by, 'new'), '-'); turned boolean := coalesce(sorted_by, 'new') LIKE '-%';
        keys uuid[]; asked record; found uuid[]; goes_on jsonb;
BEGIN
  SELECT * INTO asked FROM public.core_words_asked(kind, words, cond);
  IF public.core_comes_by('site') = 'yes' AND asked.possible THEN
    RETURN QUERY SELECT f.id, f.place FROM public.core_find_in_site(asked.must, asked.anyof, kind, cond, within, after, turned, most, by_what) f; RETURN; END IF;
  keys := public.core_search_keys(within, right_of);
  IF cardinality(keys) = 0 OR NOT asked.possible THEN RETURN QUERY SELECT NULL::uuid, NULL::jsonb; RETURN; END IF;
  IF by_what = 'new' THEN
    SELECT array_agg(f.id ORDER BY f.nth) FILTER (WHERE f.id IS NOT NULL), (array_agg(f.place) FILTER (WHERE f.id IS NULL))[1] INTO found, goes_on
      FROM public.core_find_new(keys, among, asked.must, asked.anyof, kind, cond, within, right_of, coalesce(ended, false), after, turned, most)
           WITH ORDINALITY f(id, place, nth);
  ELSE
    SELECT array_agg(f.id ORDER BY f.nth) FILTER (WHERE f.id IS NOT NULL), (array_agg(f.place) FILTER (WHERE f.id IS NULL))[1] INTO found, goes_on
      FROM public.core_find_sorted(keys, among, asked.must, asked.anyof, kind, cond, within, right_of, coalesce(ended, false), after, turned, most,
                                   nullif(substr(by_what, 8), '')) WITH ORDINALITY f(id, place, nth);
  END IF;
  RETURN QUERY SELECT u.node, NULL::jsonb FROM unnest(found) WITH ORDINALITY u(node, nth) ORDER BY u.nth;
  RETURN QUERY SELECT NULL::uuid, goes_on;
END$$;

-- ---- What only this folder uses

-- Under which keys to look: the Groups in which the caller has a Right (access/rules.sql); or the one of them that is asked for. Empty: they may not look there. Of each Node that
-- is found core_access says whether they see it. A Collection they see is no key: what others put in it would be counted, and a refusal or a short page would tell of it.
-- right_of: the caller, for all they have, or one of their Groups.
-- Where two are asked for one call (core_askers), a Node is seen only when both see it. It is looked for under the keys of the program or the service and not of the
-- person: how long the search takes, where it stops and what it refuses tell of what lies under the keys.
CREATE FUNCTION core_search_keys(within uuid, right_of uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE me public.core_acting := public.core_acting(); person uuid := CASE WHEN me.program IS NOT NULL THEN me.account ELSE me.acts_for END;
        asker uuid := (SELECT a.account FROM public.core_askers() a ORDER BY (a.account = person) IS TRUE LIMIT 1);
        keys uuid[];
BEGIN
  IF asker IS NULL THEN RETURN '{}'; END IF;
  keys := ARRAY(SELECT g."group" FROM public.core_groups_of(asker) g);
  IF right_of IS NOT NULL AND right_of IS DISTINCT FROM public.core_person() THEN
    IF right_of <> ALL (keys) THEN RETURN '{}'; END IF;
    IF within IS NULL THEN RETURN ARRAY[right_of]; END IF;
  END IF;
  RETURN CASE WHEN within = ANY (keys) THEN ARRAY[within]
              WHEN within IS NULL OR EXISTS (SELECT 1 FROM public.core_access(ARRAY[within]) a JOIN public.node n ON n.id = a.id AND n.kind <> 'Group') THEN keys ELSE '{}' END;
END$$;

-- By which words of the index the question goes: each of `must`, and one of `anyof`; NULL: none. Both NULL: the Kind is all there is to go by.
-- `possible` false: no Node can fit, for the words have none that the index knows.
CREATE FUNCTION core_words_asked(kind text, words text, cond jsonb, OUT must bigint[], OUT anyof bigint[], OUT possible boolean) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE in_text bigint[] := CASE WHEN words IS NOT NULL THEN public.core_words_of(words) END; its_kind bigint := public.core_word_of('kind', to_jsonb(kind));
BEGIN
  possible := words IS NULL OR (cardinality(in_text) > 0 AND words !~ '[[:alnum:]_]{101,}');
  SELECT w.must, w.anyof INTO must, anyof FROM public.core_condition_words(cond) w;
  must := must || in_text;
  IF kind IS NOT NULL AND cardinality(must) = 0 AND anyof IS NULL THEN must := NULL; RETURN; END IF;
  must := nullif(must || CASE WHEN kind IS NOT NULL THEN ARRAY[its_kind] END, '{}');
END$$;

-- What is linked as it is asked. Each entry must be so; of one that says `any`, one of its ways is enough. Each Node stands here once,
-- by however many ways it was found. NULL asks nothing.
-- A way is gone from its end: `to`, then its steps, the last of them first. Many ways of one question end alike («who works at what lies in Finland», «who lives in what lies
-- in Finland»): what the last way found at its first step is kept, and the next one that begins so goes on from there. kept, ones, ends: core_hop_back (own-links.sql).
CREATE FUNCTION core_linked(linked jsonb, keys uuid[], look_most int, INOUT kept smallint DEFAULT NULL, INOUT ones uuid[] DEFAULT NULL, INOUT ends uuid[] DEFAULT NULL,
                            OUT among uuid[]) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE entry jsonb; way jsonb; step record; led record; reached uuid[]; here uuid[];
        begun jsonb; begun_reached uuid[];
BEGIN
  IF linked IS NULL THEN RETURN; END IF;
  PERFORM public.core_no_guest_by_links();
  FOR entry IN SELECT e.value FROM jsonb_array_elements(linked) e(value) LOOP
    reached := '{}';
    FOR way IN SELECT w.value FROM jsonb_array_elements(coalesce(entry->'any', jsonb_build_array(entry))) w(value) LOOP
      here := ARRAY(SELECT t.id::uuid FROM jsonb_array_elements_text(way->'to') t(id));
      FOR step IN SELECT s.value AS said, row_number() OVER (ORDER BY s.nth DESC) AS nth FROM jsonb_array_elements(way->'steps') WITH ORDINALITY s(value, nth) ORDER BY s.nth DESC LOOP
        IF step.nth = 1 AND begun = jsonb_build_array(way->'to', step.said) THEN here := begun_reached; CONTINUE; END IF;
        SELECT b.reached, b.kept, b.ones, b.ends INTO led FROM public.core_step_back(here, step.said, step.nth = 1, keys, look_most, kept, ones, ends) b;
        here := led.reached; kept := led.kept; ones := led.ones; ends := led.ends;
        IF step.nth = 1 THEN begun := jsonb_build_array(way->'to', step.said); begun_reached := here; END IF;
      END LOOP;
      reached := ARRAY(SELECT unnest(reached) UNION SELECT unnest(here));
    END LOOP;
    among := CASE WHEN among IS NULL THEN reached ELSE ARRAY(SELECT unnest(among) INTERSECT SELECT unnest(reached)) END;
  END LOOP;
END$$;

-- One step of a way, gone back from these Nodes. It goes on only from what the caller sees and what has not ended, as a walk does; at_the_end: these are what was named, and
-- they may have ended. With more Nodes at the end of a step than look_most (for a search the Setting links_look_most) it is refused, for a part of them would pass for all: counted are only those
-- under the caller's keys.
CREATE FUNCTION core_step_back(nodes uuid[], step jsonb, at_the_end boolean, keys uuid[], look_most int, INOUT kept smallint, INOUT ones uuid[], INOUT ends uuid[],
                               OUT reached uuid[]) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE the_kind smallint := (step->>'kind')::smallint; outward boolean := step->>'way' = 'in'; upto int := (step->>'upto')::int; of_kind text := step->>'of_kind';      -- «in» leads to what is found, so it goes out from here
        first uuid[] := CASE WHEN at_the_end THEN nodes ELSE '{}' END; here uuid[] := nodes;
BEGIN
  reached := '{}';
  IF of_kind IS NOT NULL THEN here := ARRAY(SELECT n.id FROM public.node n WHERE n.id = ANY (here) AND n.kind = of_kind); END IF;
  FOR hop IN 1 .. upto LOOP
    here := ARRAY(SELECT a.id FROM public.core_access(here) a);
    here := ARRAY(SELECT n.id FROM public.node n WHERE n.id = ANY (here) AND (n.ended IS NULL OR n.id = ANY (first)));
    EXIT WHEN cardinality(here) = 0;
    IF outward THEN here := ARRAY(SELECT l.other FROM public.core_own_links(here, the_kind, true, keys) l);
    ELSE SELECT h.kept, h.ones, h.ends, h.tied INTO kept, ones, ends, here FROM public.core_hop_back(here, the_kind, keys, kept, ones, ends) h; END IF;
    here := ARRAY(SELECT unnest(here) EXCEPT SELECT unnest(reached));       -- so nobody goes in a circle
    EXIT WHEN cardinality(here) = 0;
    reached := reached || here;
    PERFORM public.core_not_too_linked(reached, look_most);
  END LOOP;
END$$;

-- In the order they were made: the newest first, or turned round. One page judges at most so many candidates (the Setting find_look_most): the next goes on from
-- where this one stopped, so nothing is left out.
-- By place, eight Nodes passed over cost about as much as one that is judged, and are counted so. Where fewer than one in eight is the caller's, the index is quicker.
CREATE FUNCTION core_find_new(keys uuid[], among uuid[], must bigint[], anyof bigint[], kind text, cond jsonb, within uuid, right_of uuid, ended boolean, after jsonb, turned boolean, most int)
RETURNS TABLE (id uuid, place jsonb) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE by_place boolean := among IS NULL AND kind IS NOT NULL AND must IS NULL AND anyof IS NULL; the_kind bigint[] := ARRAY[public.core_word_of('kind', to_jsonb(kind))];
        look_most int := public.core_number('find_look_most')::int; block int := public.core_first_block(most); stretch int := 2 * public.core_first_block(most);
        here bigint := (after->>'seq')::bigint; ids uuid[]; seqs bigint[]; own int; fits int[]; p int; given int := 0; judged int := 0; ends boolean := false; s record;
BEGIN
  WHILE given < most AND NOT ends AND judged < look_most LOOP
    IF by_place THEN
      SELECT * INTO s FROM public.core_stretch(keys, within, kind, false, NULL, here, turned, stretch);
      ids := s.ids; seqs := s.seqs; own := coalesce(cardinality(ids), 0); ends := s.looked < stretch; here := coalesce(s.last_seq, here);
      stretch := public.core_longer_stretch(stretch);
      by_place := own * 8 >= s.looked;
      judged := judged + greatest(s.looked / 8 - own, 0);
    ELSE
      SELECT array_agg(c.node ORDER BY c.nth), array_agg(c.seq ORDER BY c.nth) INTO ids, seqs
        FROM public.core_candidates(keys, within, among, CASE WHEN among IS NULL AND must IS NULL AND anyof IS NULL AND kind IS NOT NULL THEN the_kind ELSE must END, anyof, here, turned, look_most - judged)
             WITH ORDINALITY c(node, seq, nth);
      own := coalesce(cardinality(ids), 0); ends := own < look_most - judged; here := coalesce(seqs[own], here);
    END IF;
    p := 1;                                                  -- judged from the front, twice as many each time, until the page is full
    WHILE p <= own AND given < most LOOP
      fits := public.core_judge(ids[p : p + block - 1], kind, cond, within, right_of, ended, most - given);
      RETURN QUERY SELECT ids[p + j - 1], NULL::jsonb FROM unnest(fits) j;
      given := given + cardinality(fits);
      IF given >= most THEN here := seqs[p + fits[cardinality(fits)] - 1]; ends := false; END IF;
      p := p + block; block := 2 * block;
    END LOOP;
    judged := judged + own;
  END LOOP;
  RETURN QUERY SELECT NULL::uuid, CASE WHEN NOT ends THEN jsonb_build_object('seq', here) END;
END$$;

-- By the last change (field NULL) or by a field: times and numbers by their number before all else, then texts by the bytes of their first 200 letters, then the newer
-- one; or all that turned round. Those that do not have the field stand last both ways. A list is never cut short: with more to sort than the Setting find_sort_most it is
-- refused. The last change of one Kind has an index of its own: that order is walked as in core_find_new, and nothing is sorted.
CREATE FUNCTION core_find_sorted(keys uuid[], among uuid[], must bigint[], anyof bigint[], kind text, cond jsonb, within uuid, right_of uuid, ended boolean, after jsonb, turned boolean, most int, field text)
RETURNS TABLE (id uuid, place jsonb) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE only_kind boolean := among IS NULL AND kind IS NOT NULL AND must IS NULL AND anyof IS NULL; by_place boolean := field IS NULL AND only_kind; too_many boolean := false;
        sort_most int := public.core_number('find_sort_most')::int; look_most int := public.core_number('find_look_most')::int;
        block int := public.core_first_block(most); stretch int := 2 * public.core_first_block(most);
        found uuid[]; places jsonb[]; own int; fits int[]; p int; given int := 0; judged int := 0; here jsonb := after; s record;
BEGIN
  LOOP
    WHILE by_place LOOP
      SELECT * INTO s FROM public.core_stretch(keys, within, kind, true, to_timestamp((here->>'number')::float8), (here->>'seq')::bigint, turned, stretch);
      own := coalesce(cardinality(s.ids), 0); judged := judged + greatest(own, s.looked / 8);
      IF own > 0 THEN
        fits := public.core_judge(s.ids, kind, cond, within, right_of, ended, most - given);
        RETURN QUERY SELECT s.ids[j], NULL::jsonb FROM unnest(fits) WITH ORDINALITY q(j, nth) ORDER BY q.nth;
        given := given + cardinality(fits);
      END IF;
      IF given >= most THEN
        p := fits[cardinality(fits)];
        RETURN QUERY SELECT NULL::uuid, jsonb_build_object('there', true, 'number', extract(epoch FROM s.ats[p])::text, 'seq', s.seqs[p]); RETURN; END IF;
      IF s.looked < stretch THEN RETURN QUERY SELECT NULL::uuid, NULL::jsonb; RETURN; END IF;
      here := jsonb_build_object('there', true, 'number', extract(epoch FROM s.last_at)::text, 'seq', s.last_seq);
      IF judged >= look_most THEN RETURN QUERY SELECT NULL::uuid, here; RETURN; END IF;
      stretch := public.core_longer_stretch(stretch);
      by_place := too_many OR own * 8 >= s.looked;
    END LOOP;
    found := ARRAY(SELECT c.node FROM public.core_candidates(keys, within, among, CASE WHEN only_kind THEN ARRAY[public.core_word_of('kind', to_jsonb(kind))] ELSE must END, anyof, NULL, true, sort_most + 1) c);
    EXIT WHEN cardinality(found) <= sort_most;
    IF too_many OR field IS NOT NULL OR NOT only_kind THEN RAISE EXCEPTION 'more than % Nodes to sort: ask for fewer', sort_most USING ERRCODE = '54000'; END IF;
    too_many := true; by_place := true;                      -- too many to sort, but this order can be walked
  END LOOP;

  SELECT o.ids, o.places INTO found, places FROM public.core_put_in_order(found, field, here, turned) o;
  RETURN QUERY SELECT j.id, j.place FROM public.core_judge_sorted(found, places, kind, cond, within, right_of, ended, most - given, block) j;
END$$;

-- A page of what stands in order already, each with its own place: judged from the front until the page is full, and a last line that says where the next one begins.
CREATE FUNCTION core_judge_sorted(ids uuid[], places jsonb[], kind text, cond jsonb, within uuid, right_of uuid, ended boolean, most int, block int)
RETURNS TABLE (id uuid, place jsonb) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE own int := coalesce(cardinality(ids), 0); fits int[]; p int := 1; given int := 0;
BEGIN
  WHILE p <= own AND given < most LOOP
    fits := public.core_judge(ids[p : p + block - 1], kind, cond, within, right_of, ended, most - given);
    RETURN QUERY SELECT ids[p + j - 1], NULL::jsonb FROM unnest(fits) WITH ORDINALITY q(j, nth) ORDER BY q.nth;
    given := given + cardinality(fits);
    IF given >= most THEN RETURN QUERY SELECT NULL::uuid, places[p + fits[cardinality(fits)] - 1]; RETURN; END IF;
    p := p + block; block := 2 * block;
  END LOOP;
  RETURN QUERY SELECT NULL::uuid, NULL::jsonb;
END$$;

-- How many are judged at first, and then twice as many each time: enough that a page is mostly filled by the first.
CREATE FUNCTION core_first_block(most int) RETURNS int LANGUAGE sql IMMUTABLE AS $$ SELECT greatest(2 * most, 32) $$;

-- How far to walk next. It grows, so that a long walk takes few statements; a stretch of 20000 is as much as one of them holds at once.
CREATE FUNCTION core_longer_stretch(stretch int) RETURNS int LANGUAGE sql IMMUTABLE AS $$ SELECT least(stretch * 4, 20000) $$;

-- The next Nodes under these keys with these words, by when they were made; `within`: in this Group or Collection; `among`: of these alone.
-- The index does not give them in order, so each page sorts all of them, however few it takes: README.md, "What costs much". Only the index is allowed, whatever the planner
-- thinks of the numbers: the table is never read through. Two words may have one number in the index; with 64 bits that is left to chance.
CREATE FUNCTION core_candidates(keys uuid[], within uuid, among uuid[], must bigint[], anyof bigint[], past bigint, turned boolean, most int)
RETURNS TABLE (node uuid, seq bigint) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_custom_plan
SET enable_seqscan = off SET enable_indexscan = off SET enable_indexonlyscan = off SET enable_tidscan = off AS $$
#variable_conflict use_variable
BEGIN
  RETURN QUERY
    SELECT n.id, n.seq FROM public.node n
     WHERE n.holders <> '{}' AND n.holders && keys           -- the first is a condition of the index itself
       AND (within IS NULL OR n.holders @> ARRAY[within]) AND (among IS NULL OR n.id = ANY (among))
       AND (must IS NULL OR public.core_words_of(n.body) @> must) AND (anyof IS NULL OR public.core_words_of(n.body) && anyof)
       AND (past IS NULL OR CASE WHEN turned THEN n.seq > past ELSE n.seq < past END)
     ORDER BY CASE WHEN turned THEN n.seq ELSE -n.seq END LIMIT most;
END$$;

-- The next `most` Nodes of a Kind past a place, by when they were made or, with by_change, by the last change: which of them lie under the keys and `within`, where it stopped, and
-- how many it looked at. Fewer than `most`: the Kind has no more. What it passed over is told to nobody.
CREATE FUNCTION core_stretch(keys uuid[], within uuid, kind text, by_change boolean, past_at timestamptz, past_seq bigint, turned boolean, most int,
                             OUT ids uuid[], OUT seqs bigint[], OUT ats timestamptz[], OUT last_seq bigint, OUT last_at timestamptz, OUT looked int)
LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off SET enable_seqscan = off SET enable_bitmapscan = off SET enable_sort = off AS $$
DECLARE direction text := CASE WHEN turned THEN ' ASC' ELSE ' DESC' END; beyond text := CASE WHEN turned THEN ' > ' ELSE ' < ' END;
BEGIN
  -- EXECUTE, so that the keys are constants for the planner and each holder is looked up among them by hash. Only the words above go into the text
  EXECUTE 'WITH next AS MATERIALIZED (SELECT n.id, n.seq, n.at, n.holders FROM public.node n WHERE n.kind = $2'
       || CASE WHEN past_seq IS NULL THEN '' WHEN by_change THEN ' AND (n.at, n.seq)' || beyond || '($3, $4)' ELSE ' AND n.seq' || beyond || '$4' END
       || ' ORDER BY ' || CASE WHEN by_change THEN 'n.at' || direction || ', ' ELSE '' END || 'n.seq' || direction || ' LIMIT $5),
     numbered AS MATERIALIZED (SELECT next.*, row_number() OVER () AS nth FROM next)
     SELECT own.ids, own.seqs, own.ats, l.seq, l.at, coalesce(l.nth, 0)::int
       FROM (SELECT array_agg(o.id ORDER BY o.nth) AS ids, array_agg(o.seq ORDER BY o.nth) AS seqs, array_agg(o.at ORDER BY o.nth) AS ats
               FROM numbered o WHERE EXISTS (SELECT 1 FROM unnest(o.holders) h WHERE h = ANY ($1)) AND ($6 IS NULL OR $6 = ANY (o.holders))) own
       LEFT JOIN numbered l ON l.nth = (SELECT count(*) FROM numbered)'
    INTO ids, seqs, ats, last_seq, last_at, looked USING keys, kind, past_at, past_seq, most, within;
END$$;

-- Which of these the caller gets, by their place in the list: the first `most` that are seen now, are what was asked for, and pass the condition.
CREATE FUNCTION core_judge(ids uuid[], kind text, cond jsonb, within uuid, right_of uuid, ended boolean, most int)
RETURNS int[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE fact_kinds text[] := CASE WHEN cond IS NULL THEN '{}' ELSE public.core_fact_kinds_in(cond) END;
        recalled uuid[] := CASE WHEN fact_kinds <> '{}' THEN ARRAY(SELECT public.core_recalls(ids)) END;
        theirs uuid[] := CASE WHEN right_of IS NOT NULL THEN ARRAY(SELECT r.node FROM public.core_rights_on(right_of, ids) r) END;      -- of a Group: none
BEGIN
  RETURN ARRAY(
    SELECT seen.nth FROM (
      SELECT c.id, c.nth::int AS nth, n.body
        FROM unnest(ids) WITH ORDINALITY c(id, nth), public.core_access(ids) a, public.node n
       WHERE a.id = c.id AND n.id = c.id AND (kind IS NULL OR n.kind = kind) AND (ended OR n.ended IS NULL)
         AND (within IS NULL OR within = ANY (n.holders) AND n.id <> within)                                   -- a Group is found in itself, and does not lie there
         AND (right_of IS NULL OR right_of = ANY (n.holders) AND n.id <> right_of OR c.id = ANY (theirs))
      OFFSET 0) seen                                         -- nothing is read of a text before it is known that the caller sees it
     WHERE cond IS NULL OR public.core_holds(cond, public.core_with_facts(public.core_json(seen.body), seen.id, fact_kinds, seen.id = ANY (recalled)), now())
     ORDER BY seen.nth LIMIT most);
END$$;

-- The candidates past a place, in order, each with its own place: is the field there, the number it goes by, the beginning of its text, and `seq`. Each text is read
-- once, as json, so only the one field is ever built. The same four stand in the comparison with the place and in the order, one below the other. Only the first is never
-- turned round.
CREATE FUNCTION core_put_in_order(candidates uuid[], field text, past jsonb, turned boolean, OUT ids uuid[], OUT places jsonb[]) LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE direction text := CASE WHEN turned THEN '' ELSE ' DESC' END; beyond text := CASE WHEN turned THEN '>' ELSE '<' END;
        by_change constant text := 'SELECT n.id, n.seq, true AS there, extract(epoch FROM n.at) AS number, NULL::text AS said FROM public.node n WHERE n.id = ANY ($1) AND $2 IS NULL';
        by_field constant text := $q$
          SELECT f.id, f.seq, f.field #>> '{}' IS NOT NULL AS there, public.core_number_to_sort(f.field) AS number, left(f.field #>> '{}', 200) AS said
            FROM (SELECT n.id, n.seq, CASE WHEN public.core_json(n.body) IS NOT NULL THEN n.body::json -> $2 END AS field FROM public.node n WHERE n.id = ANY ($1) OFFSET 0) f$q$;
BEGIN
  EXECUTE format($q$
    SELECT array_agg(o.id), array_agg(jsonb_build_object('there', o.there, 'number', o.number::text, 'text', o.said, 'seq', o.seq))
      FROM (SELECT v.* FROM (%1$s) v
             WHERE $3 IS NULL OR v.there < ($3->>'there')::boolean OR v.there = ($3->>'there')::boolean
               AND (v.number IS NOT NULL, coalesce(v.number, 0), coalesce(v.said, '') COLLATE "C", v.seq) %2$s
                   ($3->>'number' IS NOT NULL, coalesce(($3->>'number')::numeric, 0), coalesce($3->>'text', ''), ($3->>'seq')::bigint)
             ORDER BY v.there DESC, (v.number IS NOT NULL)%3$s, coalesce(v.number, 0)%3$s, coalesce(v.said, '') COLLATE "C"%3$s, v.seq%3$s) o $q$,
    CASE WHEN field IS NULL THEN by_change ELSE by_field END, beyond, direction)
    INTO ids, places USING candidates, field, past;
END$$;

-- By which number a field goes in an order: a time by its seconds since 1970, a whole day by those of its beginning in UTC, a number by itself. NULL: by its text; so does a
-- number too long to stand in a place.
CREATE FUNCTION core_number_to_sort(field json) RETURNS numeric LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE said text := field #>> '{}';
BEGIN
  RETURN CASE json_typeof(field)
    WHEN 'string' THEN CASE WHEN said ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' THEN CASE WHEN pg_input_is_valid(said, 'date') THEN extract(epoch FROM said::date) END
                            ELSE public.core_seconds(said) END
    WHEN 'number' THEN CASE WHEN length(said) <= 40 AND said !~ '[eE][+-]?[0-9]{3,}' THEN said::numeric END END;
END$$;

-- ---- Two refusals of a search by links, here and in ladder.sql

CREATE FUNCTION core_no_guest_by_links() RETURNS void LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_comes_by('site') = 'yes' THEN RAISE EXCEPTION 'a guest of a Site does not search by links' USING ERRCODE = '22023'; END IF;
END$$;

CREATE FUNCTION core_not_too_linked(nodes uuid[], most int) RETURNS void LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF cardinality(nodes) > most THEN RAISE EXCEPTION 'more than % Nodes are linked so: ask for fewer', most USING ERRCODE = '54000'; END IF;
END$$;
