-- deploy/migrations/71.sql · step 70 -> 71 (core/sql/54-worker-id.sql, 13 Dec 2026): the worker's records on an Automation filed
-- only in a live Setup, **NODATA**. core_worker_record (step 42) let the worker write only on a node it may change, and its change
-- right comes from worker:automations alone. An automation filed only `in` its landed Setup (not in worker:automations) runs
-- (worker.py setups()/live_ids() load it), but its run fact was refused, so worker.py Worker.last_run filed it on the item
-- (filed_on: item) and the automation showed no runs; its cursor facts (worker.py request(): mark() and kept() after each piece of a
-- read in pieces) were refused too, so such a read stopped with a 403 after its first piece. Now the worker may also write its records
-- on a node whose body kind is Automation and that is filed `in` (link kind 5) a Setup landed on "all" (landed, scope "all") and not
-- ended (node_end), exactly the live Setups of worker.py. Facts with source worker only: no right on the node is given, nothing else
-- is widened, and the operator case (no worker identity yet) is unchanged. Same signature, settings, owner and grants (CREATE OR
-- REPLACE keeps them). NODATA: one function body; no table, column, index or trigger; nothing stored is written.
-- Undo: deploy/migrations/71.undo.sql (the step-42 body back).
-- Numbered 71, n+1 from main's step 70 (deploy/README.md, Schema steps): it may be applied right after 64-70 as a step of its own. Another change
-- also claims 71 (data step 72 follows it), so whichever merges second renumbers at merge, its from_sql then the ledger's line before.
-- from_sql: 75a3fab34787b30a
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_worker_record(item uuid, body jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  IF public.core_worker() IS NULL THEN
    IF public.core_caller() IS DISTINCT FROM public.core_operator() OR NOT public.core_may_change(item) THEN
      RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
    END IF;
  ELSIF public.core_caller() IS DISTINCT FROM public.core_worker()
     OR NOT (public.core_may_change(item)
             OR (EXISTS (SELECT 1 FROM public.node n WHERE n.id = item AND public.b2_json(n.body)->>'kind' = 'Automation')
                 AND EXISTS (SELECT 1 FROM public.link l JOIN public.landed d ON d.setup = l.dst AND d.scope = '00000000-0000-0000-0000-000000000001'::uuid
                              WHERE l.src = item AND l.kind = 5 AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = d.setup)))) THEN
    RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (item, body, 'worker') RETURNING id INTO r;
  RETURN r;
END$$;
