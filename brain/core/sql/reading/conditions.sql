-- Conditions on a record: predicate.v1 in SQL. The same answers as the worker's own evaluator (core/api/automations.py) on every case in
-- core/contracts/predicate.v1/golden; one test runs both.
--   missing    a path that is not there is SQL NULL; a present null is JSON null (exists is true)
--   time       RFC 3339 with a zone and at most 6 fraction digits, or an integer epoch as written: 1e3 and 1000.0 are not times
--   equality   jsonb's, at any depth: true is never 1, false never 0
-- A condition may also read record.facts.<kind>.<field>: the newest fact of that kind on the record that the caller may read, with `at`
-- set to when it was written.
SET ROLE core_owner;

-- The time a text says, in seconds: RFC 3339 with a zone and at most 6 fraction digits, no leap second; else NULL. The one rule of what
-- is a time, for conditions, sorted finds and the field index alike.
CREATE FUNCTION core_time_epoch(t text) RETURNS numeric LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE WHEN t ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$'
               AND substr(t, 18, 2) <> '60' AND pg_input_is_valid(t, 'timestamptz')
              THEN extract(epoch FROM t::timestamptz) END
$$;

-- The time a JSON value says: a string by core_time_epoch, or an integer epoch as written (1e3 and 1000.0 are no times).
CREATE FUNCTION core_epoch(x json) RETURNS numeric LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE
    WHEN json_typeof(x) = 'number' AND (x #>> '{}') !~ '[.eE]' THEN (x #>> '{}')::numeric
    WHEN json_typeof(x) = 'string' THEN public.core_time_epoch(x #>> '{}') END
$$;

-- One comparison, each kind on a line of its own: written as one CASE, the database set up the lists of `in` and `contains` for every record,
-- even for an eq.
CREATE FUNCTION core_cmp(o text, a jsonb, b jsonb) RETURNS boolean LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE AS $$
BEGIN
  IF o = 'eq' THEN RETURN jsonb_typeof(a) = jsonb_typeof(b) AND a = b;
  ELSIF o = 'ne' THEN RETURN NOT (jsonb_typeof(a) = jsonb_typeof(b) AND a = b);
  ELSIF o IN ('lt', 'le', 'gt', 'ge') THEN
    RETURN jsonb_typeof(a) = jsonb_typeof(b) AND CASE jsonb_typeof(a)
         WHEN 'number' THEN CASE o WHEN 'lt' THEN a::numeric < b::numeric WHEN 'le' THEN a::numeric <= b::numeric
                                   WHEN 'gt' THEN a::numeric > b::numeric ELSE a::numeric >= b::numeric END
         WHEN 'string' THEN CASE o WHEN 'lt' THEN (a #>> '{}') COLLATE "C" < (b #>> '{}') WHEN 'le' THEN (a #>> '{}') COLLATE "C" <= (b #>> '{}')
                                   WHEN 'gt' THEN (a #>> '{}') COLLATE "C" > (b #>> '{}') ELSE (a #>> '{}') COLLATE "C" >= (b #>> '{}') END
         ELSE false END;
  ELSIF o = 'in' THEN
    RETURN jsonb_typeof(b) = 'array' AND EXISTS (SELECT 1 FROM jsonb_array_elements(b) y WHERE jsonb_typeof(y) = jsonb_typeof(a) AND y = a);
  ELSIF o = 'contains' AND jsonb_typeof(a) = 'array' THEN
    RETURN EXISTS (SELECT 1 FROM jsonb_array_elements(a) y WHERE jsonb_typeof(y) = jsonb_typeof(b) AND y = b);
  ELSIF o = 'contains' AND jsonb_typeof(a) = 'string' THEN RETURN jsonb_typeof(b) = 'string' AND strpos(a #>> '{}', b #>> '{}') > 0;
  ELSIF o = 'starts_with' THEN
    RETURN jsonb_typeof(a) = 'string' AND jsonb_typeof(b) = 'string' AND starts_with(a #>> '{}', b #>> '{}');
  END IF;
  RETURN false;
END$$;

-- Whether the record holds the condition w (predicate.v1) at time t; the worker's when.holds() answers the same, held to it by
-- predicate.v1's golden cases. b is the record's body as text, r is b2_json(b), parsed once: each condition is one lookup in r. A number of the record's own under a time test is still read from the text, because core_epoch
-- needs it as written (jsonb writes 1e3 as 1000); a number of a fact (record.facts.<kind>.<field>) is read from the fact, which is
-- stored as jsonb, so it has no other form. `in` for a string, a number, true, false or null is jsonb's own @>, the same equality. A record with one key
-- twice is read as jsonb and the worker read it: the last one counts.
CREATE FUNCTION core_when_rec(r jsonb, b text, w jsonb, t timestamptz) RETURNS boolean LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE j text; a jsonb; i jsonb; y boolean; x jsonb; k text[]; o text; v text; e numeric; now_s numeric := extract(epoch FROM t);
BEGIN
  IF w IS NULL OR w = '{}'::jsonb THEN RETURN true; END IF;
  j := CASE WHEN w ? 'all' THEN 'all' ELSE 'any' END;
  a := w -> j;
  FOR n IN 0 .. coalesce(jsonb_array_length(a), 0) - 1 LOOP
    i := a -> n;
    IF i ? 'all' OR i ? 'any' THEN y := public.core_when_rec(r, b, i, t);
    ELSE
      k := string_to_array(i ->> 'path', '.'); o := i ->> 'op';
      x := CASE WHEN k[1] = 'record' THEN CASE WHEN cardinality(k) = 1 THEN coalesce(r, 'null'::jsonb) ELSE r #> k[2:] END END;
      IF o = 'exists' THEN y := x IS NOT NULL;
      ELSIF o = 'missing' THEN y := x IS NULL;
      ELSIF x IS NULL THEN y := false;
      ELSIF o IN ('past', 'future', 'past_within', 'future_within') THEN
        v := x #>> '{}';
        e := CASE jsonb_typeof(x) WHEN 'string' THEN public.core_time_epoch(v)
             WHEN 'number' THEN public.core_epoch(CASE WHEN k[2] = 'facts' THEN x::json ELSE b::json #> k[2:] END) END;
        y := coalesce(CASE o WHEN 'past' THEN e <= now_s WHEN 'future' THEN e > now_s
                             WHEN 'past_within' THEN e <= now_s AND e >= now_s - (i ->> 'value')::numeric
                             ELSE e > now_s AND e <= now_s + (i ->> 'value')::numeric END, false);
      ELSIF o = 'in' AND jsonb_typeof(i -> 'value') = 'array' AND jsonb_typeof(x) NOT IN ('array', 'object') THEN y := (i -> 'value') @> x;
      ELSE y := public.core_cmp(o, x, i -> 'value'); END IF;
    END IF;
    IF j = 'all' AND NOT y THEN RETURN false; END IF;
    IF j = 'any' AND y THEN RETURN true; END IF;
  END LOOP;
  RETURN j = 'all';
END$$;

-- the fact kinds a where reads through record.facts.<kind>[...], at any depth of all/any; '{}' when none (NULL where: none)
CREATE FUNCTION core_where_fact_kinds(w jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE PARALLEL SAFE
SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE t(x) AS (
    SELECT w WHERE jsonb_typeof(w) = 'object'
    UNION ALL
    SELECT e FROM t, jsonb_array_elements(CASE WHEN jsonb_typeof(coalesce(t.x -> 'all', t.x -> 'any')) = 'array'
                                               THEN coalesce(t.x -> 'all', t.x -> 'any') ELSE '[]'::jsonb END) e
     WHERE jsonb_typeof(e) = 'object')
  SELECT coalesce(array_agg(DISTINCT split_part(t.x ->> 'path', '.', 3)), '{}'::text[]) FROM t
   WHERE t.x ->> 'path' LIKE 'record.facts.%' AND split_part(t.x ->> 'path', '.', 3) <> ''
$$;

-- Sorting is off: the newest fact comes first in fact_kind_newest, and a record may have thousands of a kind.
-- r (a parsed record) with facts: {<kind>: <the newest fact of it n's reader may read, its body with at>} for each kind of fk; r as it is
-- when fk is empty or r is no JSON object. chg: the caller may change n (core_access); res: core_reserved_source (change-only facts)
CREATE FUNCTION core_rec_facts(r jsonb, n uuid, fk text[], chg boolean, res text[]) RETURNS jsonb LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp SET enable_sort = off SET enable_incremental_sort = off AS $$
  SELECT CASE WHEN fk IS NULL OR cardinality(fk) = 0 OR r IS NULL OR jsonb_typeof(r) <> 'object' THEN r
    ELSE r || jsonb_build_object('facts', coalesce((
      SELECT jsonb_object_agg(k.k, f.b) FROM unnest(fk) k(k), LATERAL (
        SELECT CASE WHEN jsonb_typeof(ff.body) = 'object' THEN ff.body ELSE '{}'::jsonb END
               || jsonb_build_object('at', to_char(ff.at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')) AS b
          FROM public.fact_all ff
         WHERE ff.node = n AND (ff.body ->> 'kind') = k.k
           AND (coalesce(chg, false) OR NOT public.core_fact_change_only(ff.source, ff.body, coalesce(res, '{}'::text[])))
         ORDER BY ff.at DESC, ff.id DESC LIMIT 1) f), '{}'::jsonb)) END
$$;
