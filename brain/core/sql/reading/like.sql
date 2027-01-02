-- What is like a new thing, asked before it is made: is it there already under this name, or under nearly this one. «Northwind Trader» finds «Northwind Traders»,
-- «Sales Head» the Head of Sales. «Acme Inc» finds «Acme», and «Blue Ventures» not «Green Ventures». Asked by `make` of the Packages (unless_like), for one name at a time.
--
-- Names are compared by their trigrams (pg_trgm), and looked up in the index node_like together with who holds the Node: so other people's names cost nothing. It never
-- refuses: with a usual name it looks at no more than the Setting like_look_most, and the nearest of those are the answer.
SET ROLE core_owner;

-- * Of this Kind, what the caller sees and has not ended: all of the very same name, and the `near` nearest of the others. The best of its names counts for a Node.
CREATE FUNCTION core_like(kind text, name text, near int) RETURNS TABLE (id uuid, called text, likeness real, same boolean) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off SET pg_trgm.similarity_threshold = 0.4 SET pg_trgm.word_similarity_threshold = 0.4 AS $$
#variable_conflict use_variable
DECLARE keys uuid[] := public.core_search_keys(NULL, NULL); wanted text := lower(btrim(name)); there uuid[]; like_from real := public.core_setting('like_from')::real / 100;
        look_most int := public.core_number('like_look_most')::int;
BEGIN
  IF cardinality(keys) = 0 OR coalesce(wanted, '') = '' THEN RETURN; END IF;
  PERFORM set_config('pg_trgm.similarity_threshold', like_from::text, true), set_config('pg_trgm.word_similarity_threshold', like_from::text, true);    -- the SET above takes them back at the end
  there := public.core_with_words(keys, kind, wanted, look_most)
        || public.core_nearly(keys, kind, wanted, look_most);
  RETURN QUERY
    WITH named AS (
      SELECT DISTINCT ON (n.id) n.id, c.name AS called, public.similarity(wanted, lower(c.name)) AS likeness, lower(btrim(c.name)) = wanted AS same
        FROM (SELECT s.id, public.core_json(s.body) AS fields FROM public.core_seen_of(there, kind) s OFFSET 0) n CROSS JOIN LATERAL (
          SELECT n.fields->>'name' UNION ALL SELECT jsonb_array_elements_text(CASE jsonb_typeof(n.fields->'also') WHEN 'array' THEN n.fields->'also' ELSE '[]' END)) c(name)
       WHERE c.name IS NOT NULL ORDER BY n.id, 4 DESC, 3 DESC),
    placed AS (SELECT d.*, row_number() OVER (PARTITION BY d.same ORDER BY d.likeness DESC, d.id) AS place FROM named d WHERE d.same OR d.likeness >= like_from)
    SELECT p.id, p.called, p.likeness, p.same FROM placed p WHERE p.same OR p.place <= near ORDER BY p.same DESC, p.likeness DESC, p.id;
END$$;

-- * The Nodes of this Kind with this very value in this field, in small letters: one domain is one company, one address one person.
CREATE FUNCTION core_same(kind text, field text, value text) RETURNS TABLE (id uuid) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE keys uuid[] := public.core_search_keys(NULL, NULL); wanted text := lower(btrim(value));
BEGIN
  IF cardinality(keys) = 0 OR coalesce(wanted, '') = '' THEN RETURN; END IF;
  RETURN QUERY
    SELECT n.id FROM public.core_seen_of(public.core_with_words(keys, kind, wanted, public.core_number('like_look_most')::int), kind) n
     WHERE lower(btrim(public.core_json(n.body)->>field)) = wanted ORDER BY n.id;
END$$;

-- ---- What only this file uses

-- Those whose `name`, or a name in `also`, has enough trigrams in common with this one: `most` of each. Only node_like is allowed, as node_find is in core_candidates: the
-- coalesce is the condition of that index and stands in no other question, node_find's own is not said, and IS TRUE keeps the indexes by Kind out.
CREATE FUNCTION core_nearly(keys uuid[], kind text, wanted text, most int) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off
SET plan_cache_mode = force_custom_plan SET enable_seqscan = off SET enable_indexscan = off SET enable_indexonlyscan = off SET enable_tidscan = off AS $$
#variable_conflict use_variable
BEGIN
  RETURN ARRAY(SELECT n.id FROM public.node n WHERE coalesce(public.core_json(n.body)->>'name', public.core_json(n.body)->>'also') IS NOT NULL AND n.holders && keys
                  AND lower(public.core_json(n.body)->>'name') OPERATOR(public.%) wanted AND (n.kind = kind) IS TRUE LIMIT most)
      || ARRAY(SELECT n.id FROM public.node n WHERE coalesce(public.core_json(n.body)->>'name', public.core_json(n.body)->>'also') IS NOT NULL AND n.holders && keys
                  AND lower(public.core_json(n.body)->>'also') OPERATOR(public.%>) wanted AND (n.kind = kind) IS TRUE LIMIT most);
END$$;

-- Those with all these words somewhere in their text, by the index of words: whoever has the very name or value is among them.
CREATE FUNCTION core_with_words(keys uuid[], kind text, words text, most int) RETURNS uuid[] LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(SELECT c.node FROM public.core_candidates($1, NULL, NULL, public.core_words_of($3) || public.core_word_of('kind', to_jsonb($2)), NULL, NULL, true, $4) c) $$;

-- Of these the ones the caller sees, of this Kind and not ended, with their text. By their ids and by itself: inside the questions above the planner would rather read
-- the whole Kind.
CREATE FUNCTION core_seen_of(ids uuid[], kind text) RETURNS TABLE (id uuid, body text) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE seen uuid[] := ARRAY(SELECT a.id FROM public.core_access(ids) a);
BEGIN RETURN QUERY SELECT n.id, n.body FROM public.node n WHERE n.id = ANY (seen) AND n.ended IS NULL AND n.kind = kind;
END$$;
