-- fixtures/core-company/worker.sql · STAND ONLY: the worker's identity (W3) on a stand this fixture bootstraps, with bootstrap.sql's
-- statements; the fixture's root is the operator, named in core_operator_id as first-operator.sql names one. Loaded after fx.sql and
-- gen.sql, and outside the fixture's checksum: it is the core's node, not the fixture's data.
BEGIN;
SET LOCAL ROLE core_owner;
INSERT INTO core_operator_id (id) VALUES (fx.id(1)) ON CONFLICT DO NOTHING;
SET LOCAL ROLE core_app;
SELECT set_config('core.caller', core_operator()::text, true);
SELECT set_config('core.caller', core_key_id('core:worker')::text, true);   -- the operator's key core:worker: the caller becomes that id
SELECT core_node_self('{"kind":"Identity","name":"Worker"}');
SET LOCAL ROLE core_owner;
SELECT core_worker_id_rebuild();
COMMIT;
