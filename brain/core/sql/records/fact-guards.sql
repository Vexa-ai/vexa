-- Who may write which source, and why a write happened: the guards every fact passes before it is written.
SET ROLE core_owner;

-- ---- Who may write which source
-- What a caller's own statement may not write: a reserved source or a look-alike of one; a meter limit, a release or a loop cap,
-- unless the caller is an operator; a consent on somebody else's node.
CREATE FUNCTION fact_reserved() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF (NEW.source = 'core' OR left(NEW.source, 5) = 'core:') AND current_user <> 'core_rec' THEN   -- `core`: by core_rec alone (records/hand-over.sql)
    RAISE EXCEPTION 'source "core" is written by the database only' USING ERRCODE = '42501';
  END IF;
  IF current_user IN ('core_owner', 'core_rec') THEN RETURN NEW; END IF;   -- fails closed; only the core's own roles pass
  -- look-alikes too (case, spaces, - and _): a source is compared after folding
  IF EXISTS (SELECT 1 FROM public.core_reserved_source r WHERE public.core_fold(r.source) = public.core_fold(NEW.source))
     OR public.core_fold(NEW.source) = public.core_fold('confirm')
     OR public.core_fold(NEW.source) = 'core' OR left(public.core_fold(NEW.source), 5) = 'core:' THEN
    RAISE EXCEPTION 'source "%" is written by the core only', NEW.source USING ERRCODE = '42501';
  END IF;
  IF NEW.body ? 'meter'
     AND (NEW.body ? 'limit'                                                               -- a limit
          OR (NEW.body ? 'use' AND NOT (jsonb_typeof(NEW.body->'use') = 'number' AND (NEW.body->>'use')::numeric > 0)))   -- a release
     AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'a meter limit or a release is written by a member of the operator group only' USING ERRCODE = '42501';
  END IF;
  IF NEW.body->>'kind' = 'loop-cap' AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'a loop cap is written by a member of the operator group only' USING ERRCODE = '42501';
  END IF;
  -- a consent on a person's node is written by that person only
  IF public.core_fold(NEW.source) = 'consent' AND NEW.node IS DISTINCT FROM public.core_caller() THEN
    RAISE EXCEPTION 'a consent is written by the person on their own node' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER fact_a_reserved BEFORE INSERT ON fact FOR EACH ROW EXECUTE FUNCTION fact_reserved();

-- ---- Why a write happened
-- The worker runs an automation's step in a transaction that sets core.cause; every fact written in it carries that as body.cause.
-- A write in a tool session that holds a lease carries the lease (work/agent-sessions.sql). Nobody else may name a cause: outside a step,
-- the source automation:<id> and a body with its own `cause` are refused. depth counts the hops of a chain.
CREATE FUNCTION fact_cause() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := current_setting('core.cause', true); j jsonb; s text := current_setting('core.session', true); l jsonb;
BEGIN
  IF c IS NULL OR c = '' THEN                         -- not in an automation: nobody claims to be one
    IF left(NEW.source, 11) = 'automation:' THEN
      RAISE EXCEPTION 'source "automation:..." is written by the worker only' USING ERRCODE = '42501';
    END IF;
    IF NEW.body ? 'cause' THEN                            -- a cause is the core's, not a caller's own key: refused, not dropped
      RAISE EXCEPTION 'a fact body may not carry its own cause: the core writes it' USING ERRCODE = '22023';
    END IF;
    IF s IS NOT NULL AND s ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN   -- the session's lease
      l := public.core_tool_session_lease(s::uuid);
      IF l IS NOT NULL AND l ? 'job' AND l ? 'rev' THEN       -- record.v1 cause, the lease form: {job, rev, session}
        NEW.body := NEW.body || jsonb_build_object('cause', jsonb_build_object('job', l->'job', 'rev', l->'rev', 'session', s));
      END IF;
    END IF;
    RETURN NEW;
  END IF;
  BEGIN j := c::jsonb; EXCEPTION WHEN invalid_text_representation THEN j := NULL; END;   -- not JSON: refused below
  IF j IS NULL OR jsonb_typeof(j) <> 'object' OR jsonb_typeof(j->'depth') <> 'number' OR (j->>'depth')::numeric < 1
     OR (j->>'depth')::numeric <> trunc((j->>'depth')::numeric) OR NOT (j ? 'automation' AND j ? 'rev' AND j ? 'item') THEN
    RAISE EXCEPTION 'a write in an automation carries a valid cause (depth a whole number, at least 1)' USING ERRCODE = '42501';
  END IF;
  NEW.body := NEW.body || jsonb_build_object('cause', j);
  RETURN NEW;
END$$;
CREATE TRIGGER fact_b_cause BEFORE INSERT ON fact FOR EACH ROW EXECUTE FUNCTION fact_cause();
