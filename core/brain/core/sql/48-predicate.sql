-- core/sql/48-predicate.sql · predicate.v1 in SQL: core_when(ctx, w, t) answers what the worker's own evaluator (automations.py) answers on every case in
-- core/contracts/predicate.v1/golden (the core's 56_predicate.py runs both over them). ctx {"record": ...} as json, which keeps each number as
-- written; t is the clock for past, future and the windows. A path missing is SQL NULL; a present null is JSON null (exists is true), as
-- at_path's MISSING and None. A time is RFC 3339 with a zone, or an integer epoch written without exponent or fraction: 1e3 and 1000.0
-- are not times, as epoch() refuses the float json.loads gives for them (jsonb would write 1e3 as 1000, so the record is read as json).
-- A time has at most 6 fraction digits: one with more is no time here and in epoch() (datetime keeps 6, timestamptz rounds the
-- rest), and find's check refuses one in a where. Equality is jsonb's at any depth: true is never 1, false never 0.
SET ROLE core_owner;
CREATE FUNCTION core_epoch(x json) RETURNS numeric LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE
    WHEN json_typeof(x) = 'number' AND (x #>> '{}') !~ '[.eE]' THEN (x #>> '{}')::numeric             -- an integer epoch, as written
    WHEN json_typeof(x) = 'string'
         AND (x #>> '{}') ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([.][0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$'
         AND substr(x #>> '{}', 18, 2) <> '60' AND pg_input_is_valid(x #>> '{}', 'timestamptz')
      THEN extract(epoch FROM (x #>> '{}')::timestamptz) END                                          -- RFC 3339 with a zone
$$;
CREATE FUNCTION core_cmp(o text, a jsonb, b jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
  SELECT CASE
    WHEN o = 'eq' THEN jsonb_typeof(a) = jsonb_typeof(b) AND a = b
    WHEN o = 'ne' THEN NOT (jsonb_typeof(a) = jsonb_typeof(b) AND a = b)
    WHEN o IN ('lt', 'le', 'gt', 'ge') THEN jsonb_typeof(a) = jsonb_typeof(b) AND CASE jsonb_typeof(a)
         WHEN 'number' THEN CASE o WHEN 'lt' THEN a::numeric < b::numeric WHEN 'le' THEN a::numeric <= b::numeric
                                   WHEN 'gt' THEN a::numeric > b::numeric ELSE a::numeric >= b::numeric END
         WHEN 'string' THEN CASE o WHEN 'lt' THEN (a #>> '{}') COLLATE "C" < (b #>> '{}') WHEN 'le' THEN (a #>> '{}') COLLATE "C" <= (b #>> '{}')
                                   WHEN 'gt' THEN (a #>> '{}') COLLATE "C" > (b #>> '{}') ELSE (a #>> '{}') COLLATE "C" >= (b #>> '{}') END
         ELSE false END
    WHEN o = 'in' THEN jsonb_typeof(b) = 'array' AND EXISTS (SELECT 1 FROM jsonb_array_elements(b) y WHERE jsonb_typeof(y) = jsonb_typeof(a) AND y = a)
    WHEN o = 'contains' THEN CASE jsonb_typeof(a)
         WHEN 'array' THEN EXISTS (SELECT 1 FROM jsonb_array_elements(a) y WHERE jsonb_typeof(y) = jsonb_typeof(b) AND y = b)
         WHEN 'string' THEN jsonb_typeof(b) = 'string' AND strpos(a #>> '{}', b #>> '{}') > 0 ELSE false END
    WHEN o = 'starts_with' THEN jsonb_typeof(a) = 'string' AND jsonb_typeof(b) = 'string' AND starts_with(a #>> '{}', b #>> '{}')
    ELSE false END
$$;
CREATE FUNCTION core_when(ctx json, w jsonb, t timestamptz) RETURNS boolean LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE j text; i jsonb; r boolean; x json; o text; e numeric; now_s numeric := extract(epoch FROM t);
BEGIN
  IF w IS NULL OR w = '{}'::jsonb THEN RETURN true; END IF;
  j := CASE WHEN w ? 'all' THEN 'all' ELSE 'any' END;
  FOR i IN SELECT jsonb_array_elements(w -> j) LOOP
    IF i ? 'all' OR i ? 'any' THEN r := public.core_when(ctx, i, t);
    ELSE
      x := ctx #> string_to_array(i ->> 'path', '.'); o := i ->> 'op';
      e := CASE WHEN o IN ('past', 'future', 'past_within', 'future_within') AND x IS NOT NULL THEN public.core_epoch(x) END;
      r := CASE
        WHEN o = 'exists' THEN x IS NOT NULL
        WHEN o = 'missing' THEN x IS NULL
        WHEN x IS NULL THEN false
        WHEN o = 'past' THEN coalesce(e <= now_s, false)
        WHEN o = 'future' THEN coalesce(e > now_s, false)
        WHEN o = 'past_within' THEN coalesce(e <= now_s AND e >= now_s - (i ->> 'value')::numeric, false)
        WHEN o = 'future_within' THEN coalesce(e > now_s AND e <= now_s + (i ->> 'value')::numeric, false)
        ELSE public.core_cmp(o, x::jsonb, i -> 'value') END;
    END IF;
    IF j = 'all' AND NOT r THEN RETURN false; END IF;
    IF j = 'any' AND r THEN RETURN true; END IF;
  END LOOP;
  RETURN j = 'all';
END$$;
REVOKE ALL ON FUNCTION core_epoch(json), core_cmp(text, jsonb, jsonb), core_when(json, jsonb, timestamptz) FROM PUBLIC;
