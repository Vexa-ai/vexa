-- deploy/migrations/24.sql · step 23 -> 24 (core/sql/34-confirm.sql): the confirm record:
-- reserved source "confirm" and core_confirm_record, written only inside the confirm door's
-- transaction (core.via = 'confirm'). Writes NO stored row: "confirm" is reserved in code (the fact guard fact_reserved, the read
-- policy fact_see and core_stream are replaced, catalog only; core_reserved_source is untouched), so the backup proof does not
-- apply; adds one new function. Code of step 19 runs on it unchanged.
-- Was step 20 (core/sql/30-confirm.sql) ; renumbered 24 after task bounds.
-- from_sql: e793528ec6260da8
-- compat_min: 19
SET ROLE core_owner;

-- "confirm" is reserved by CODE, not by a stored row (this step writes no row of data): the three readers of the reserved
-- sources each name it themselves, with exactly the behaviour a core_reserved_source row would give:
--   1. the fact guard refuses it (and its look-alikes, after folding) from any caller's own statement;
--   2. the read rule (policy fact_see) shows a confirm fact only to holders of change on its node;
--   3. the change stream (core_stream) lists it only to holders of change.
-- A policy and two functions are replaced (catalog only); core_reserved_source is not touched.
CREATE OR REPLACE FUNCTION fact_reserved() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF current_user IN ('core_owner', 'core_rec') THEN RETURN NEW; END IF;   -- S4: fails closed; only the core's own roles pass
  -- F5: look-alikes too (case, spaces, - and _): a source is compared after folding
  IF EXISTS (SELECT 1 FROM public.core_reserved_source r WHERE public.core_fold(r.source) = public.core_fold(NEW.source))
     OR public.core_fold(NEW.source) = public.core_fold('confirm')
     OR public.core_fold(NEW.source) = 'core' OR left(public.core_fold(NEW.source), 5) = 'core:' THEN
    RAISE EXCEPTION 'source "%" is written by the core only', NEW.source USING ERRCODE = '42501';
  END IF;
  IF NEW.body ? 'meter' AND (NEW.body ? 'limit' OR NOT (jsonb_typeof(NEW.body->'use') = 'number' AND (NEW.body->>'use')::numeric > 0))
     AND (NEW.body ? 'limit' OR NEW.body ? 'use') AND public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'a meter limit or a release is written by the operator only' USING ERRCODE = '42501';
  END IF;
  IF NEW.body->>'kind' = 'loop-cap' AND public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'a loop cap is written by the operator only' USING ERRCODE = '42501';
  END IF;
  -- F3: a consent on a person's node is written by that person only
  IF public.core_fold(NEW.source) = 'consent' AND NEW.node IS DISTINCT FROM public.core_caller() THEN
    RAISE EXCEPTION 'a consent is written by the person on their own node' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$$;
DO $$
DECLARE q text;
BEGIN
  SELECT qual INTO q FROM pg_policies WHERE schemaname = 'public' AND tablename = 'fact' AND policyname = 'fact_see';
  EXECUTE 'DROP POLICY fact_see ON fact';
  EXECUTE 'CREATE POLICY fact_see ON fact FOR SELECT USING (CASE WHEN fact.source = ''confirm'' THEN public.core_may_change(fact.node)'
       || ' ELSE (' || q || ') END)';
END$$;
CREATE OR REPLACE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM public.fact f
   WHERE f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.id > coalesce(after, 0)
     AND (nodes IS NULL OR f.node = ANY (nodes))
     AND nullif(current_setting('core.caller', true), '') IS NOT NULL
     AND CASE WHEN f.source = 'worker' AND (f.body->>'kind') = 'run' THEN public.core_may_see(f.node)
              WHEN f.source = 'core' OR left(f.source, 5) = 'core:' OR f.source = 'consent' OR f.source = 'confirm'
                   OR f.source IN (SELECT r.source FROM public.core_reserved_source r) THEN public.core_may_change(f.node)
              ELSE public.core_may_see(f.node) END
   ORDER BY f.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1)
$$;

CREATE FUNCTION core_confirm_record(node uuid, choice text, request_rev int, approves_node uuid, approves_rev int, approves_sha256 text,
  type_node uuid, type_rev int) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint; via text := current_setting('core.via', true); me uuid := public.core_caller();
BEGIN
  IF via IS DISTINCT FROM 'confirm' THEN
    RAISE EXCEPTION 'a confirm comes only from the confirm door' USING ERRCODE = '42501';
  END IF;
  IF me IS NULL OR node IS NULL OR NOT public.core_may_change(node) THEN
    RAISE EXCEPTION 'may not confirm on this node' USING ERRCODE = '42501';
  END IF;
  IF choice IS NULL OR length(choice) NOT BETWEEN 1 AND 40 OR choice ~ '[[:cntrl:]]' OR request_rev IS NULL OR request_rev < 1
     OR (approves_sha256 IS NOT NULL AND approves_sha256 !~ '^[0-9a-f]{64}$')
     OR ((approves_node IS NULL) <> (approves_rev IS NULL) OR (approves_node IS NULL) <> (approves_sha256 IS NULL))
     OR (approves_rev IS NOT NULL AND approves_rev < 1) OR type_node IS NULL OR type_rev IS NULL OR type_rev < 1 THEN
    RAISE EXCEPTION 'a confirm names a choice, the revision read and, if any, what it approves' USING ERRCODE = '22023';
  END IF;
  -- the closing edit: this node is now at request_rev + 1, and that edit was made in this transaction by this caller
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = core_confirm_record.node AND n.rev = request_rev + 1)
     OR NOT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = core_confirm_record.node AND f.source = 'core'
                     AND f.body->>'op' = 'node.edit' AND f.body->>'rev' = (request_rev + 1)::text
                     AND f.tx = pg_current_xact_id() AND f.by = me) THEN
    RAISE EXCEPTION 'a confirm goes with its own edit of the node, in the same act' USING ERRCODE = '42501';
  END IF;
  -- what it approves and the Type that said what an answer is: exactly as they stand now, in this act (review findings 1 and 6)
  IF approves_node IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = approves_node AND n.rev = approves_rev
       AND public.core_may_see(n.id) AND encode(sha256(convert_to(n.body, 'UTF8')), 'hex') = approves_sha256) THEN
    RAISE EXCEPTION 'what it approves is not at the revision and bytes that were confirmed' USING ERRCODE = '42501';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = type_node AND n.rev = type_rev AND public.core_may_see(n.id)) THEN
    RAISE EXCEPTION 'the answer''s definition is not at the revision that was read' USING ERRCODE = '42501';
  END IF;
  IF EXISTS (SELECT 1 FROM public.fact f WHERE f.node = core_confirm_record.node AND f.source = 'confirm' AND f.tx = pg_current_xact_id()) THEN
    RAISE EXCEPTION 'one confirm per act' USING ERRCODE = '42501';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (core_confirm_record.node,
    jsonb_build_object('op', 'confirm', 'choice', choice, 'request_rev', request_rev, 'approves_node', approves_node,
                       'approves_rev', approves_rev, 'approves_sha256', approves_sha256, 'type_node', type_node, 'type_rev', type_rev,
                       'via', via), 'confirm')
  RETURNING id INTO r;
  RETURN r;
END$$;
REVOKE ALL ON FUNCTION core_confirm_record(uuid, text, int, uuid, int, text, uuid, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_confirm_record(uuid, text, int, uuid, int, text, uuid, int) TO core_app;
