-- deploy/migrations/20.sql · step 19 -> 20 (core/sql/30-cause.sql): the cause on every fact an automation step writes (a body
-- carrying its own cause, or a source automation:<id> outside an automation, is refused), and one hook fact per (node, event_id,
-- writer) from a broker source. Additive: a trigger and a unique index (compat_min 19: older code never sets core.cause).
-- from_sql: 557f399c497d4c9a
-- compat_min: 19
SET ROLE core_owner;

CREATE FUNCTION fact_cause() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := current_setting('core.cause', true); j jsonb;
BEGIN
  IF c IS NULL OR c = '' THEN                         -- not in an automation: nobody claims to be one
    IF left(NEW.source, 11) = 'automation:' THEN
      RAISE EXCEPTION 'source "automation:..." is written by the worker only' USING ERRCODE = '42501';
    END IF;
    IF NEW.body ? 'cause' THEN                            -- a cause is the core's, never a caller's own key: refused, not dropped
      RAISE EXCEPTION 'a fact body may not carry its own cause: the core writes it' USING ERRCODE = '22023';
    END IF;
    RETURN NEW;
  END IF;
  BEGIN j := c::jsonb; EXCEPTION WHEN others THEN j := NULL; END;
  IF j IS NULL OR jsonb_typeof(j) <> 'object' OR jsonb_typeof(j->'depth') <> 'number' OR (j->>'depth')::numeric NOT IN (1, 2, 3)
     OR NOT (j ? 'automation' AND j ? 'rev' AND j ? 'item') THEN
    RAISE EXCEPTION 'a write in an automation carries a valid cause (depth 1 to 3)' USING ERRCODE = '42501';
  END IF;
  NEW.body := NEW.body || jsonb_build_object('cause', j);
  RETURN NEW;
END$$;
CREATE TRIGGER fact_b_cause BEFORE INSERT ON fact FOR EACH ROW EXECUTE FUNCTION fact_cause();

CREATE UNIQUE INDEX fact_hook_once ON fact (node, (body->>'event_id'), by) WHERE body->>'kind' = 'hook' AND left(source, 7) = 'broker:';
