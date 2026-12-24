-- deploy/migrations/71.undo.sql · the undo of step 71 (deploy/migrations/71.sql, core/sql/54-worker-id.sql), by hand only.
-- deploy/bin/migrate does not read it (it applies <n>.sql alone and refuses a downgrade), and sqlguard checks only <n>.sql.
-- What it does: core_worker_record gets its step-42 body back, same signature, settings and grants (CREATE OR REPLACE keeps them):
-- the worker writes its records only on a node it may change, so a run fact of an automation filed only in a live Setup is refused
-- again (worker.py files it on the item). Nothing stored is touched: run facts already written stay.
-- When: brain-api of step 71 has to come back off while the database stays (step-70 code does not rely on the wider check). Run it as
-- the migrating role, then delete step 71's line so migrate sees the database at step 70:
--   psql "$ADMIN_DSN" -v ON_ERROR_STOP=1 -1 -f deploy/migrations/71.undo.sql
--   psql "$ADMIN_DSN" -c "DELETE FROM brain_deploy.schema_version WHERE seq = 71"
-- from_step: 71 · to_sql: 75a3fab34787b30a (step 70's core/sql)
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_worker_record(item uuid, body jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  IF public.core_worker() IS NULL THEN
    IF public.core_caller() IS DISTINCT FROM public.core_operator() OR NOT public.core_may_change(item) THEN
      RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
    END IF;
  ELSIF public.core_caller() IS DISTINCT FROM public.core_worker() OR NOT public.core_may_change(item) THEN
    RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (item, body, 'worker') RETURNING id INTO r;
  RETURN r;
END$$;
