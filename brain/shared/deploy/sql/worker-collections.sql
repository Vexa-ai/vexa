-- The worker's three collections at the operator's keys: worker:queue (its work items), worker:stops and worker:automations, made by the
-- operator where missing, and change on each for the worker's identity once it exists (core_worker_ensure gives it only when it makes
-- the identity, so a brain whose identity came first gets it here). A new brain has none of them until this runs, and its worker then
-- finds no queue to claim from. Run by migrate on a fresh install only, as the installing role, and by the Compose install after
-- migrate at every start; a second run writes nothing.
BEGIN;
SET LOCAL ROLE core_app;
SELECT set_config('core.caller', core_operator()::text, true);
SELECT count(*) AS made FROM (
  SELECT core_node_key(k, json_build_object('kind', 'Collection', 'name', k)::text)
    FROM unnest(ARRAY['worker:queue', 'worker:stops', 'worker:automations']) AS k
   WHERE NOT EXISTS (SELECT 1 FROM node WHERE id = core_key_id(k))) AS m;
INSERT INTO link (src, dst, kind)
  SELECT core_worker(), n.id, 3 FROM node n
   WHERE core_worker() IS NOT NULL AND n.id IN (core_key_id('worker:queue'), core_key_id('worker:stops'), core_key_id('worker:automations'))
     AND NOT EXISTS (SELECT 1 FROM link l WHERE l.src = core_worker() AND l.dst = n.id AND l.kind = 3);
COMMIT;
