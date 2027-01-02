-- By which words a Node is found: the words of its text, and its short fields as words of their own. The index node_find (indexes.sql) is made of them, so
-- this file is loaded before the tables.
SET ROLE core_owner;
CREATE EXTENSION pg_trgm;                                      -- names that are nearly alike. PostgreSQL brings it along, and the owner of a database may make it

-- ---- What others call

-- * All a text is found by, as sorted numbers. Never NULL. plpgsql: core_json is looked up when it is called.
CREATE FUNCTION core_words_of(body text) RETURNS bigint[] LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE fields jsonb := public.core_json(body);
BEGIN
  RETURN public.core_word_numbers(public.core_words_in(body) || ARRAY(SELECT public.core_field_word(f.key, f.value) FROM jsonb_each(fields) f));
END$$;

-- * One field with its value, as the number core_words_of gives for it. NULL: the index cannot answer, ask the Node itself.
CREATE FUNCTION core_word_of(field text, value jsonb) RETURNS bigint LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN hashtextextended(public.core_field_word(field, value), 0);
END$$;

-- ---- What they are made of. No SET: the two above have set it, and without it these are worked out in one go for each word.

-- The words of a text: in lower case, split on anything that is not a letter, a digit or _, each once. Words over 100 characters are left out: nobody
-- searches for them.
CREATE FUNCTION core_words_in(body text) RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT ARRAY(SELECT DISTINCT w FROM unnest(regexp_split_to_array(lower(coalesce(body, '')), '[^[:alnum:]_]+')) w WHERE w <> '' AND length(w) <= 100) $$;

-- A field and its value as one word: #kind:Task, #size=12. NULL when the value is no text of 1 to 94 characters and no number as short.
-- No word of a text begins with #.
CREATE FUNCTION core_field_word(field text, value jsonb) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT '#' || field || v.said
    FROM (SELECT CASE jsonb_typeof(value) WHEN 'string' THEN ':' || (value #>> '{}') WHEN 'number' THEN '=' || trim_scale((value #>> '{}')::numeric)::text END AS said) v
   WHERE length(v.said) BETWEEN 2 AND 95 AND field ~ '^[A-Za-z_][A-Za-z0-9_]{0,63}$' $$;

-- Words as numbers, 64 bits of a hash each. Two words with one number only make a Node a candidate: what it holds is asked of it again.
CREATE FUNCTION core_word_numbers(words text[]) RETURNS bigint[] LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT ARRAY(SELECT DISTINCT hashtextextended(w, 0) FROM unnest(words) w WHERE w IS NOT NULL ORDER BY 1) $$;
