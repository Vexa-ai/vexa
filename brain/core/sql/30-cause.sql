-- core/sql/30-cause.sql · why a write happened (automation.v1 cause; worker rebuild; contracts sealed 24 Nov 2026).
--   * The worker inside brain-api runs an automation's step in a transaction that sets `core.cause` (set_config, local to the
--     transaction) to {automation, rev, item, event?, depth}. Outside one, a fact may not carry source automation:<id> (refused)
--     and a body that carries its own `cause` key is refused (400), so a cause is never forged. Every fact inserted in that transaction gets it as body.cause: the
--     facts the step writes and the change records node_rec and link_rec write. depth counts the hops of a chain; it has no top here
--     (schema step 33, 2 Dec 2026: the worker stops a chain on a loop or its starter's cap a minute (operator's Limits record),
--     never on a fixed depth), and anyone who may see a fact sees why it was written. The core's cause replaces a `cause`
--     key the step's own body carried. No caller can set it: only brain-api connects (deploy/README.md § Nobody connects directly),
--     and brain-api sets it only in the worker.
--   * A malformed cause, or a depth that is not a whole number of at least 1, refuses the write (fails closed).
--   * broker.v1 event: one hook fact per (node, event_id, writer) from a broker source; a replay is 23505, which brain-api answers
--     409. The writer is in the key so nobody can take an event id first and block the broker's own hook.
--     The same index (fact_once) keeps one receipt per (caller's node, request id, caller) (49-request.sql); kind is in the key,
--     so an event id and a request id never collide.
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
  IF j IS NULL OR jsonb_typeof(j) <> 'object' OR jsonb_typeof(j->'depth') <> 'number' OR (j->>'depth')::numeric < 1
     OR (j->>'depth')::numeric <> trunc((j->>'depth')::numeric) OR NOT (j ? 'automation' AND j ? 'rev' AND j ? 'item') THEN
    RAISE EXCEPTION 'a write in an automation carries a valid cause (depth a whole number, at least 1)' USING ERRCODE = '42501';
  END IF;
  NEW.body := NEW.body || jsonb_build_object('cause', j);
  RETURN NEW;
END$$;
CREATE TRIGGER fact_b_cause BEFORE INSERT ON fact FOR EACH ROW EXECUTE FUNCTION fact_cause();

CREATE UNIQUE INDEX fact_once ON fact (node, (body->>'kind'), (CASE body->>'kind' WHEN 'hook' THEN body->>'event_id' ELSE body->>'request' END), by)
  WHERE (body->>'kind' = 'hook' AND left(source, 7) = 'broker:') OR (body->>'kind' = 'receipt' AND source = 'core');
