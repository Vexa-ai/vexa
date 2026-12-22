-- deploy/migrations/33.sql · step 32 -> 33 (core/sql/30-cause.sql): a cause's depth has no top. fact_cause() accepted depth 1, 2 or 3
-- only; it now accepts any whole number of at least 1, so a chain of automations is no longer cut at its fourth hop by the database
-- (the worker stops a chain on a loop or on its starter's cap a minute, read from the operator's Limits record).
-- One function replaced in place, same name, same trigger; no table, column, index or policy. Every cause valid before stays valid,
-- so code of step 19..32 runs on it unchanged. Undo: the step 32 function (depth IN (1, 2, 3)), CREATE OR REPLACE again.
-- from_sql: c6bfeb4dc37d501a
-- compat_min: 19
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION fact_cause() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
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
  IF j IS NULL OR jsonb_typeof(j) <> 'object' OR jsonb_typeof(j->'depth') <> 'number' OR (j->>'depth')::numeric < 1
     OR (j->>'depth')::numeric <> trunc((j->>'depth')::numeric) OR NOT (j ? 'automation' AND j ? 'rev' AND j ? 'item') THEN
    RAISE EXCEPTION 'a write in an automation carries a valid cause (depth a whole number, at least 1)' USING ERRCODE = '42501';
  END IF;
  NEW.body := NEW.body || jsonb_build_object('cause', j);
  RETURN NEW;
END$$;

RESET ROLE;
