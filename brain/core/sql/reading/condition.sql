-- A condition on the fields of a Node, or on its newest Fact of a kind. The database judges those of a search, and core/api/language those of a run: by one page,
-- shared/contracts/language, and with one answer. What each operation takes and gives stands there. A search knows those that compare, and no others; core/api/language knows them
-- all, and has looked whether the condition is written right, before it comes here.
--
--   nothing   what is not there, or cannot be worked out. Here it is SQL NULL. A null that stands in the text is there: JSON null
--
-- A Node fits only when that is surely so. Nothing is no yes, and «not» around it is none either.
SET ROLE core_owner;

-- Does the Node fit at this moment. `record`: its text read as JSON, with its Facts if the condition asks for them. In a group, one that settles it ends it: those after
-- it are not looked at.
CREATE FUNCTION core_holds(cond jsonb, record jsonb, at timestamptz) RETURNS boolean LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE one jsonb;
BEGIN
  IF cond ? 'all' THEN
    FOR one IN SELECT * FROM jsonb_array_elements(cond->'all') LOOP
      IF NOT public.core_holds(one, record, at) THEN RETURN false; END IF;
    END LOOP;
    RETURN true;
  ELSIF cond ? 'any' THEN
    FOR one IN SELECT * FROM jsonb_array_elements(cond->'any') LOOP
      IF public.core_holds(one, record, at) THEN RETURN true; END IF;
    END LOOP;
    RETURN false;
  END IF;
  RETURN coalesce(public.core_value(cond, record, at) = 'true', false);
END$$;

-- By which words of the index the Nodes that fit are found: each of `must`, and one of `anyof`; NULL: none. A field that is to have one value gives a word,
-- the first field with several to choose from gives `anyof`. What has no word limits nothing here: every Node found is asked the whole condition in any case.
CREATE FUNCTION core_condition_words(cond jsonb, OUT must bigint[], OUT anyof bigint[]) LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE items jsonb := CASE WHEN cond ? 'all' THEN cond->'all' WHEN cond->>'op' = 'and' THEN cond->'args' WHEN cond IS NOT NULL THEN jsonb_build_array(cond) ELSE '[]' END;
        words bigint[];
BEGIN
  must := '{}';
  FOR words IN SELECT ARRAY(SELECT DISTINCT public.core_word_of(w.field, v) FROM unnest(w.wanted) v)
                 FROM jsonb_array_elements(items) item, public.core_field_wanted(item) w LOOP
    IF array_position(words, NULL) IS NOT NULL THEN CONTINUE; END IF;
    IF cardinality(words) = 1 THEN must := must || words; ELSE anyof := coalesce(anyof, words); END IF;
  END LOOP;
END$$;

-- Which kinds of Facts a condition reads, at any depth: record.facts.<kind>.<field>.
CREATE FUNCTION core_fact_kinds_in(cond jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(SELECT DISTINCT split_part(p #>> '{}', '.', 3) FROM jsonb_path_query(cond, '$.** ? (@.op == "get").args[0]') p WHERE p #>> '{}' LIKE 'record.facts.%') $$;

-- The record with "facts": {<kind>: the newest Fact of it that this caller may read, and when it was written, as `at`}. As it is when no Facts are asked for.
-- Sorting is off: the index gives the newest first, and a Node may have thousands of one kind.
CREATE FUNCTION core_with_facts(record jsonb, node uuid, kinds text[], recalled boolean) RETURNS jsonb LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp SET enable_sort = off SET enable_incremental_sort = off AS $$
BEGIN
  IF cardinality(kinds) = 0 OR jsonb_typeof(record) IS DISTINCT FROM 'object' THEN RETURN record; END IF;
  RETURN record || jsonb_build_object('facts', coalesce((
    SELECT jsonb_object_agg(k.kind, newest.body)
      FROM unnest(kinds) k(kind), LATERAL (
        SELECT f.body || jsonb_build_object('at', to_char(f.at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')) AS body
          FROM public.fact f
         WHERE f.node = core_with_facts.node AND f.body->>'kind' = k.kind AND public.core_fact_seen(f.node, f.source, f.body, f.by, core_with_facts.recalled)
         ORDER BY f.at DESC, f.id DESC LIMIT 1) newest), '{}'));
END$$;

-- The one field that a condition limits to certain values, and those values: `eq`, `in`, or `any` of these on one field. No row when it does not.
CREATE FUNCTION core_field_wanted(cond jsonb) RETURNS TABLE (field text, wanted jsonb[]) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH one AS (
    SELECT CASE WHEN c->>'op' IN ('eq', 'in') AND c #>> '{args,0,op}' = 'get' THEN substring(c #>> '{args,0,args,0}' FROM '^record[.]([A-Za-z_][A-Za-z0-9_]{0,63})$') END AS field,
           CASE WHEN c->>'op' = 'in' AND jsonb_typeof(c #> '{args,1}') = 'array' THEN c #> '{args,1}' ELSE jsonb_build_array(c #> '{args,1}') END AS values
      FROM jsonb_array_elements(CASE WHEN cond ? 'any' THEN cond->'any' WHEN cond->>'op' = 'or' THEN cond->'args' ELSE jsonb_build_array(cond) END) c)
  SELECT min(one.field), array_agg(v) FROM one LEFT JOIN LATERAL jsonb_array_elements(one.values) v ON true
  HAVING count(*) = count(one.field) AND count(DISTINCT one.field) = 1 AND min(one.field) <> 'facts' $$;

-- ---- What a value in it comes to, for this record

-- What a value comes to; NULL: nothing. What was read is never taken for an operation: what a person wrote stays data, whatever it looks like.
CREATE FUNCTION core_value(said jsonb, record jsonb, at timestamptz) RETURNS jsonb LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE op text; args jsonb; arg jsonb; one jsonb; two jsonb; n numeric; unsure boolean := false;
BEGIN
  IF said IS NULL OR jsonb_typeof(said) NOT IN ('object', 'array') OR NOT jsonb_path_exists(said, '$.**.op') THEN RETURN said; END IF;
  IF NOT public.core_is_operation(said) THEN                 -- plain data with an operation in it. One hole, and it is not what was meant
    -- OFFSET 0: each member is worked out once, however often the line above names it. Without it lists inside lists would double at every level
    IF jsonb_typeof(said) = 'object' THEN
      RETURN (SELECT CASE WHEN bool_and(i.v IS NOT NULL) THEN jsonb_object_agg(i.key, i.v) END
                FROM (SELECT e.key, public.core_value(e.value, record, at) AS v FROM jsonb_each(said) e OFFSET 0) i);
    END IF;
    RETURN (SELECT CASE WHEN bool_and(i.v IS NOT NULL) THEN jsonb_agg(i.v ORDER BY i.nth) END
              FROM (SELECT e.nth, public.core_value(e.v, record, at) AS v FROM jsonb_array_elements(said) WITH ORDINALITY e(v, nth) OFFSET 0) i);
  END IF;
  op := said->>'op'; args := said->'args';

  -- those that need not have all their arguments, or take any number of them
  CASE op
    WHEN 'get' THEN RETURN record #> (string_to_array(args->>0, '.'))[2:];
    WHEN 'exists' THEN RETURN to_jsonb(public.core_value(args->0, record, at) IS NOT NULL);
    WHEN 'missing' THEN RETURN to_jsonb(public.core_value(args->0, record, at) IS NULL);
    WHEN 'now' THEN RETURN to_jsonb(public.core_time_text(at));
    WHEN 'and', 'or' THEN                                    -- one sure answer settles it, even beside something that is not known
      FOR arg IN SELECT * FROM jsonb_array_elements(args) LOOP
        one := public.core_value(arg, record, at);
        IF one = to_jsonb(op = 'or') THEN RETURN one; END IF;
        unsure := unsure OR coalesce(jsonb_typeof(one) <> 'boolean', true);
      END LOOP;
      RETURN CASE WHEN NOT unsure THEN to_jsonb(op = 'and') END;
    ELSE NULL;
  END CASE;

  -- those that need them all: one that is nothing makes the whole nothing
  one := public.core_value(args->0, record, at); two := public.core_value(args->1, record, at);
  IF one IS NULL OR (two IS NULL AND args->1 IS NOT NULL) THEN RETURN NULL; END IF;
  CASE op
    WHEN 'eq' THEN RETURN to_jsonb(one = two);
    WHEN 'ne' THEN RETURN to_jsonb(one <> two);
    WHEN 'lt', 'le', 'gt', 'ge' THEN RETURN to_jsonb(public.core_in_order(op, one, two));
    WHEN 'in' THEN RETURN CASE jsonb_typeof(two) WHEN 'array' THEN to_jsonb(EXISTS (SELECT 1 FROM jsonb_array_elements(two) e(v) WHERE e.v = one)) END;
    WHEN 'contains' THEN
      RETURN CASE jsonb_typeof(one) WHEN 'array' THEN to_jsonb(EXISTS (SELECT 1 FROM jsonb_array_elements(one) e(v) WHERE e.v = two))
                                    WHEN 'string' THEN CASE WHEN jsonb_typeof(two) = 'string' THEN to_jsonb(strpos(one #>> '{}', two #>> '{}') > 0) END END;
    WHEN 'starts_with' THEN RETURN CASE WHEN jsonb_typeof(one) = 'string' AND jsonb_typeof(two) = 'string' THEN to_jsonb(starts_with(one #>> '{}', two #>> '{}')) END;
    WHEN 'not' THEN RETURN CASE one WHEN 'true' THEN 'false'::jsonb WHEN 'false' THEN 'true'::jsonb END;
    WHEN 'past' THEN RETURN to_jsonb(public.core_time_said(one) <= extract(epoch FROM at));
    WHEN 'future' THEN RETURN to_jsonb(public.core_time_said(one) > extract(epoch FROM at));
    WHEN 'now_plus' THEN                                     -- ahead as far as the Setting says; further is nothing
      n := public.core_whole(one);
      RETURN CASE WHEN n BETWEEN -366 * 86400 AND public.core_number('now_plus_days') * 86400
                  THEN to_jsonb(public.core_time_text(at + make_interval(secs => n::float8))) END;
    WHEN 'field' THEN RETURN one #> string_to_array(two #>> '{}', '.');        -- the API writes it for what it could not work out before: there it is nothing
    ELSE RAISE EXCEPTION 'a search has no operation %', op USING ERRCODE = '22023';
  END CASE;
END$$;

-- Whether this is an operation, {"op", "args"}, or plain data.
CREATE FUNCTION core_is_operation(said jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE WHEN jsonb_typeof(said) = 'object' THEN said ?& '{op,args}' AND said - '{op,args}'::text[] = '{}' ELSE false END $$;

-- The time a value says, in seconds since 1970: a time as a text, or whole seconds. NULL: it is no time.
CREATE FUNCTION core_time_said(v jsonb) RETURNS numeric LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE jsonb_typeof(v) WHEN 'string' THEN public.core_seconds(v #>> '{}') WHEN 'number' THEN public.core_whole(v) END $$;

-- The time a text says, in seconds since 1970: with its zone, and at most six digits of a second. NULL: it is no time.
CREATE FUNCTION core_seconds(t text) RETURNS numeric LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN CASE WHEN t ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$'
               AND substr(t, 12, 2) <> '24' AND substr(t, 18, 2) <> '60' AND pg_input_is_valid(t, 'timestamptz') THEN extract(epoch FROM t::timestamptz) END;
END$$;

-- A time as the language writes it: to the second, in UTC.
CREATE FUNCTION core_time_text(t timestamptz) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT to_char(t AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') $$;

-- A whole number, or NULL: 1000 is one, 1000.0 is not.
CREATE FUNCTION core_whole(v jsonb) RETURNS numeric LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE jsonb_typeof(v) WHEN 'number' THEN CASE WHEN (v #>> '{}') !~ '[.]' AND abs(v::numeric) <= 9007199254740992 THEN v::numeric END END $$;    -- 2^53: past it JSON loses digits

-- Two numbers, or two texts by the numbers of their letters. Any other pair has no order: that is nothing, and not no.
CREATE FUNCTION core_in_order(op text, one jsonb, other jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE op WHEN 'lt' THEN c.way < 0 WHEN 'le' THEN c.way <= 0 WHEN 'gt' THEN c.way > 0 ELSE c.way >= 0 END
    FROM (SELECT CASE WHEN jsonb_typeof(one) = 'number' AND jsonb_typeof(other) = 'number' THEN sign(one::numeric - other::numeric)
                      WHEN jsonb_typeof(one) = 'string' AND jsonb_typeof(other) = 'string' THEN
                        CASE WHEN one = other THEN 0 WHEN (one #>> '{}') COLLATE "C" < (other #>> '{}') COLLATE "C" THEN -1 ELSE 1 END END AS way) c $$;
