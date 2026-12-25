-- Limits: usage counted against a declared limit on a node, exactly, under any number of callers.
--   a limit    a fact {"meter": k, "limit": L}, written by an operator, or by a setup in force (packages/kinds.sql); L null takes it away
--   a use      a fact {"meter": k, "use": n}; a negative n is a release
-- Over the limit the fact is refused (VX001); with no limit declared it is refused too (VX002). So "may this start" is the same call as
-- "add the fact": there is no second call to forget. All callers on one node go one at a time.
SET ROLE core_owner;

-- The counter, worked out from the facts as closure is from the links: written only by the trigger below.
CREATE TABLE meter (
  node uuid   NOT NULL,
  key  text   NOT NULL,
  used bigint NOT NULL DEFAULT 0 CHECK (used >= 0),
  lim  bigint,                       -- NULL: no limit is declared any more
  PRIMARY KEY (node, key)
) WITH (fillfactor = 50);
CREATE FUNCTION fact_meter() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text := NEW.body->>'meter'; a bigint; u bigint; l bigint;
BEGIN
  IF k IS NULL THEN RETURN NEW; END IF;
  IF NEW.body ? 'limit' THEN
    INSERT INTO public.meter (node, key, lim) VALUES (NEW.node, k, (NEW.body->>'limit')::bigint)
      ON CONFLICT (node, key) DO UPDATE SET lim = EXCLUDED.lim;
    RETURN NEW;
  END IF;
  a := (NEW.body->>'use')::bigint;
  IF a IS NULL THEN RETURN NEW; END IF;
  UPDATE public.meter SET used = used + a WHERE node = NEW.node AND key = k AND (used + a <= lim OR (lim IS NULL AND a <= 0));   -- waits for the row lock, then re-checks
  IF NOT FOUND THEN
    SELECT used, lim INTO u, l FROM public.meter WHERE node = NEW.node AND key = k;
    IF l IS NULL THEN RAISE EXCEPTION 'no limit declared for meter %', k USING ERRCODE = 'VX002'; END IF;
    RAISE EXCEPTION 'over limit: used % + % > limit %', u, a, l USING ERRCODE = 'VX001';
  END IF;
  RETURN NEW;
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
-- The cap is the newest loop-cap fact an operator wrote on the node; anyone who may see the node pays one unit.
CREATE FUNCTION core_cap_charge(node uuid, key text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE cap bigint;
BEGIN
  IF NOT public.core_may_see(node) OR key !~ '^loop-changes-[0-9-]+$' THEN RAISE EXCEPTION 'no such cap' USING ERRCODE = '42501'; END IF;
  SELECT CASE WHEN jsonb_typeof(f.body->'limit') = 'number' THEN (f.body->>'limit')::bigint END INTO cap FROM public.fact f
   WHERE f.node = core_cap_charge.node AND f.body->>'kind' = 'loop-cap' AND public.core_operator_member(f.by) ORDER BY f.id DESC LIMIT 1;
  IF cap IS NULL THEN RAISE EXCEPTION 'no daily cap declared by the operator' USING ERRCODE = 'VX002'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.meter m WHERE m.node = core_cap_charge.node AND m.key = core_cap_charge.key AND m.lim = cap) THEN
    INSERT INTO public.fact (node, body, source) VALUES (core_cap_charge.node, jsonb_build_object('meter', key, 'limit', cap), 'brain-api:loop-cap');
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (core_cap_charge.node, jsonb_build_object('meter', key, 'use', 1), 'brain-api:loop-cap');
END$$;

-- ---- Upkeep
-- What the counter must equal, from the facts alone, and the differences.
CREATE VIEW meter_rebuilt AS
  SELECT node, body->>'meter' AS key, coalesce(sum((body->>'use')::bigint), 0)::bigint AS used,
         (array_agg((body->>'limit')::bigint ORDER BY id DESC) FILTER (WHERE body ? 'limit'))[1] AS lim
  FROM fact WHERE body ? 'meter' GROUP BY 1, 2;
CREATE VIEW meter_diff AS
  (SELECT node, key, used, lim FROM meter EXCEPT SELECT node, key, used, lim FROM meter_rebuilt)
  UNION ALL (SELECT node, key, used, lim FROM meter_rebuilt EXCEPT SELECT node, key, used, lim FROM meter);

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_cap_charge(uuid, text) TO core_app;
