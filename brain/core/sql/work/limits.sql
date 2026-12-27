-- Limits: usage counted against a declared limit on a node, exactly, under any number of callers.
--   a limit    a fact {"meter": k, "limit": L}, written by an operator, or by a setup in force (packages/kinds.sql)
--   a use      a fact {"meter": k, "use": n}; a negative n is a release
-- Over the limit the fact is refused (VX001); with no limit declared it is refused too (VX002). So "may this start" is the same call as
-- "add the fact": there is no second call to forget. All callers on one node go one at a time.
-- A use is counted and not kept: the counter is the whole record of it. A day's counter (a key that ends in its date) keeps its limit on
-- the counter alone, and is let go after meters_keep_days.
SET ROLE core_owner;

-- The counter: written only by the trigger below.
CREATE TABLE meter (
  node uuid   NOT NULL,
  key  text   NOT NULL,
  used bigint NOT NULL DEFAULT 0 CHECK (used >= 0),
  lim  bigint NOT NULL,
  PRIMARY KEY (node, key)
) WITH (fillfactor = 50);
-- A day's counter: its key ends in the date it counts. A key that ends in no real date is no day's.
CREATE FUNCTION core_meter_day(key text) RETURNS date LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF key !~ '[0-9]{4}-[0-9]{2}-[0-9]{2}$' THEN RETURN NULL; END IF;
  RETURN right(key, 10)::date;
EXCEPTION WHEN datetime_field_overflow OR invalid_datetime_format THEN RETURN NULL;
END$$;

-- Adds a to the counter, or refuses: over the limit (VX001), no limit declared (VX002). Callers on one node wait for the row lock.
CREATE FUNCTION core_meter_add(node uuid, key text, a bigint) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE u bigint; l bigint;
BEGIN
  UPDATE public.meter m SET used = m.used + a WHERE m.node = core_meter_add.node AND m.key = core_meter_add.key AND m.used + a <= m.lim;
  IF FOUND THEN RETURN; END IF;
  SELECT m.used, m.lim INTO u, l FROM public.meter m WHERE m.node = core_meter_add.node AND m.key = core_meter_add.key;
  IF NOT FOUND THEN RAISE EXCEPTION 'no limit declared for meter %', key USING ERRCODE = 'VX002'; END IF;
  RAISE EXCEPTION 'over limit: used % + % > limit %', u, a, l USING ERRCODE = 'VX001';
END$$;

-- A use, and a day's limit, are not kept as facts: the trigger gives no row. The row's own check is then never reached, so the change
-- right it asks is asked here, before the counter is read.
CREATE FUNCTION fact_meter() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text := NEW.body->>'meter'; a bigint;
BEGIN
  IF k IS NULL THEN RETURN NEW; END IF;
  IF NEW.body ? 'limit' AND public.core_meter_day(k) IS NULL THEN
    INSERT INTO public.meter (node, key, lim) VALUES (NEW.node, k, (NEW.body->>'limit')::bigint)
      ON CONFLICT (node, key) DO UPDATE SET lim = EXCLUDED.lim;
    RETURN NEW;
  END IF;
  a := (NEW.body->>'use')::bigint;
  IF NOT NEW.body ? 'limit' AND a IS NULL THEN RETURN NEW; END IF;
  -- an erase folds the uses it takes away into one sum, which the counter already holds
  IF a IS NOT NULL AND EXISTS (SELECT 1 FROM public.core_erasing e WHERE e.xid = pg_current_xact_id()) THEN RETURN NEW; END IF;
  IF NOT public.core_may_change(NEW.node) THEN RAISE EXCEPTION 'no change right on the node' USING ERRCODE = '42501'; END IF;
  IF NEW.body ? 'limit' THEN
    INSERT INTO public.meter (node, key, lim) VALUES (NEW.node, k, (NEW.body->>'limit')::bigint)
      ON CONFLICT (node, key) DO UPDATE SET lim = EXCLUDED.lim;
  ELSE
    PERFORM public.core_meter_add(NEW.node, k, a);
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER fact_meter_i BEFORE INSERT ON fact FOR EACH ROW EXECUTE FUNCTION fact_meter();

-- Seen by whoever may see the node: the wall of node_see (access/walls.sql).
GRANT SELECT ON meter TO core_app;
ALTER TABLE meter ENABLE ROW LEVEL SECURITY;
ALTER TABLE meter FORCE ROW LEVEL SECURITY;
CREATE POLICY meter_see ON meter FOR SELECT USING (
  EXISTS (SELECT 1 FROM public.link_grant a WHERE a.dst = meter.node AND (a.until IS NULL OR a.until > now()))
  OR EXISTS (SELECT 1 FROM public.closure c JOIN public.link_grant a ON a.dst = c.anc
             WHERE c.node = meter.node AND c.kind = 5 AND (a.until IS NULL OR a.until > now())));

-- ---- The daily cap of a loop
-- The cap is the newest loop-cap fact an operator wrote on the node; anyone who may see the node pays one unit, on the day's counter.
CREATE FUNCTION core_cap_charge(node uuid, key text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE cap bigint;
BEGIN
  IF NOT public.core_may_see(node) OR key !~ '^loop-changes-[0-9-]+$' THEN RAISE EXCEPTION 'no such cap' USING ERRCODE = '42501'; END IF;
  SELECT CASE WHEN jsonb_typeof(f.body->'limit') = 'number' THEN (f.body->>'limit')::bigint END INTO cap FROM public.fact f
   WHERE f.node = core_cap_charge.node AND f.body->>'kind' = 'loop-cap' AND public.core_operator_member(f.by) ORDER BY f.id DESC LIMIT 1;
  IF cap IS NULL THEN RAISE EXCEPTION 'no daily cap declared by the operator' USING ERRCODE = 'VX002'; END IF;
  INSERT INTO public.meter AS m (node, key, lim) VALUES (core_cap_charge.node, key, cap)
    ON CONFLICT ON CONSTRAINT meter_pkey DO UPDATE SET lim = EXCLUDED.lim WHERE m.lim <> EXCLUDED.lim;
  PERFORM public.core_meter_add(core_cap_charge.node, key, 1);
END$$;

-- ---- Upkeep
-- What holds of every counter whose limit is a fact: its limit is the newest one declared. A use is on the counter alone, so nothing else
-- can be checked against the facts.
CREATE VIEW meter_limit_diff AS
  SELECT m.node, m.key, m.lim, d.lim AS declared FROM public.meter m
    CROSS JOIN LATERAL (SELECT (f.body->>'limit')::bigint AS lim FROM public.fact f
                         WHERE f.node = m.node AND f.body->>'meter' = m.key AND f.body ? 'limit' ORDER BY f.id DESC LIMIT 1) d
   WHERE public.core_meter_day(m.key) IS NULL AND d.lim IS DISTINCT FROM m.lim;

-- Lets go at most `most` day counters whose day is more than meters_keep_days past; how many. Unset: none. Today's is never one of them.
CREATE FUNCTION core_meters_end(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d jsonb; n int;
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'counters are let go by the worker' USING ERRCODE = '42501';
  END IF;
  SELECT s.value INTO d FROM public.core_setting s WHERE s.key = 'meters_keep_days';
  IF d IS NULL OR jsonb_typeof(d) <> 'number' THEN RETURN 0; END IF;
  DELETE FROM public.meter m WHERE (m.node, m.key) IN (
    SELECT o.node, o.key FROM public.meter o
     WHERE public.core_meter_day(o.key) < current_date - (d #>> '{}')::int
     LIMIT least(greatest(coalesce(most, 0), 0), 1000) FOR UPDATE SKIP LOCKED);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_cap_charge(uuid, text), core_meters_end(int) TO core_app;
