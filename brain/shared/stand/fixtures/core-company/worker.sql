-- fixtures/core-company/worker.sql · STAND ONLY: the worker's identity (W3) on a stand this fixture bootstraps, with bootstrap.sql's
-- statements; the fixture's root is the operator (core_operator() reads "all"'s creator). Loaded after fx.sql and gen.sql, and
-- outside the fixture's checksum: it is the core's node, not the fixture's data.
BEGIN;
SET LOCAL ROLE core_app;
SELECT set_config('core.caller', core_operator()::text, true);
SELECT set_config('core.caller', core_key_id('core:worker')::text, true);   -- the operator's key core:worker: the caller becomes that id
SELECT core_node_self('{"kind":"Identity","name":"Worker"}');
SET LOCAL ROLE core_owner;
SELECT core_worker_repair();
COMMIT;
