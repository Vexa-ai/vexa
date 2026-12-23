-- core/sql/09-gate.sql · the gate: usage counted against a declared limit on a named node, exactly, under any number of callers.
-- A limit fact is {"meter": k, "limit": L}; a usage fact is {"meter": k, "use": n} (n may be negative: a release).
-- Over the limit the fact is refused (SQLSTATE VX001); usage with no limit declared is refused (VX002).
-- So "may this start" is the same call as "add the fact": there is no second call to forget.
-- Who may declare a limit or add usage: whoever may change the node (the walls, 08).
-- Proven by: A13 (64 callers to exhaustion, three runs: usage ended at exactly the limit; counter = rebuild from the facts).
-- Known limit, accepted: all callers on ONE node go one at a time (A13: 7.45 ms typical with 64 callers on one node,
-- synchronous_commit off; with durable writes the ceiling is the disk's and is not measured).
-- Not settled: two limit facts at the same instant apply in arrival order (A13 finding 4, not tested).
SET ROLE core_owner;

-- derived from fact, like closure from link: written only by the trigger below; rebuildable (view meter_rebuilt)
CREATE TABLE meter (
  node uuid   NOT NULL,
  key  text   NOT NULL,
  used bigint NOT NULL DEFAULT 0 CHECK (used >= 0),
  lim  bigint NOT NULL,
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
  UPDATE public.meter SET used = used + a WHERE node = NEW.node AND key = k AND used + a <= lim;   -- waits for the row lock, then re-checks
  IF NOT FOUND THEN
    SELECT used, lim INTO u, l FROM public.meter WHERE node = NEW.node AND key = k;
    IF NOT FOUND THEN RAISE EXCEPTION 'no limit declared for meter %', k USING ERRCODE = 'VX002'; END IF;
    RAISE EXCEPTION 'over limit: used % + % > limit %', u, a, l USING ERRCODE = 'VX001';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER fact_meter_i BEFORE INSERT ON fact FOR EACH ROW EXECUTE FUNCTION fact_meter();

-- the counter is seen by whoever may see the node (the same wall as node_see, 08)
GRANT SELECT ON meter TO core_app;
ALTER TABLE meter ENABLE ROW LEVEL SECURITY;
ALTER TABLE meter FORCE ROW LEVEL SECURITY;
CREATE POLICY meter_see ON meter FOR SELECT USING (
  EXISTS (SELECT 1 FROM public.link_grant a WHERE a.dst = meter.node AND (a.until IS NULL OR a.until > now()))
  OR EXISTS (SELECT 1 FROM public.closure c JOIN public.link_grant a ON a.dst = c.anc
             WHERE c.node = meter.node AND c.kind = 5 AND (a.until IS NULL OR a.until > now())));

-- for the owner: what the counter must equal, from the facts alone, and the differences
CREATE VIEW meter_rebuilt AS
  SELECT node, body->>'meter' AS key, coalesce(sum((body->>'use')::bigint), 0)::bigint AS used,
         (array_agg((body->>'limit')::bigint ORDER BY id DESC) FILTER (WHERE body ? 'limit'))[1] AS lim
  FROM fact WHERE body ? 'meter' GROUP BY 1, 2;
CREATE VIEW meter_diff AS
  (SELECT node, key, used, lim FROM meter EXCEPT SELECT node, key, used, lim FROM meter_rebuilt)
  UNION ALL (SELECT node, key, used, lim FROM meter_rebuilt EXCEPT SELECT node, key, used, lim FROM meter);
