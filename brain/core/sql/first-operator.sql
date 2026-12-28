-- The first records of a new brain: the operator, "all", the operators' group and the record of limits.
-- Everything else comes with packages. Loaded last by create-database.sh, in the same transaction as the files of `order`, so a
-- brain is made whole or not at all. Refused on a brain that already holds a record.
--
--   email    the address of the first operator; a bad one refuses the whole install
--
-- Written by core_app through the rules, with the operator as the caller. Only "all" is written by the owner: its id is the same in
-- every brain. Without the record of limits (shared/contracts/limits.v1) the core refuses its reads. Prints the operator's id.
SELECT gen_random_uuid() AS operator \gset
SET LOCAL ROLE core_app;
DO $$ BEGIN IF EXISTS (SELECT 1 FROM node) THEN RAISE EXCEPTION 'the brain already holds records; the first operator is named once, in a new brain'; END IF; END $$;
SELECT set_config('core.caller', (:'operator')::uuid::text, true);
SELECT core_node_self('{"kind":"Person","first_operator":true}');
SET LOCAL ROLE core_owner;
INSERT INTO node (id, body) VALUES ('00000000-0000-0000-0000-000000000001', 'all');
INSERT INTO core_operator_id (id) VALUES ((:'operator')::uuid);   -- the one definition of the operator
SET LOCAL ROLE core_app;
SELECT core_node_key('operator:group', E'{\n "kind": "Group",\n "name": "Operator"\n}\n');
INSERT INTO link (src, dst, kind) VALUES (core_key_id('operator:group'), core_key_id('operator:group'), 2);   -- 2 see: the group sees itself
INSERT INTO link (src, dst, kind) VALUES ((:'operator')::uuid, core_key_id('operator:group'), 1);   -- 1 member: the operator named at install is the group's first
-- the default Limits record: the operator edits it like any record of its own
SELECT core_node_key('operator:limits', $limits${
 "kind": "Limits",
 "name": "Limits",
 "read_by": "the core: every policy limit it applies (core/api/limits/limits.py)",
 "values": {
  "automation_steps": 10,
  "automation_on_fail": 3,
  "request_pieces": 50,
  "mapping_items": 1000,
  "mapping_items_default": 500,
  "schedule_min_seconds": 60,
  "schedule_max_seconds": 604800,
  "now_plus_days": 366,
  "now_plus_minutes": 60,
  "due_lead_seconds": 2592000,
  "for_each_nodes": 200,
  "fanout_nodes": 50,
  "fanout_reads": 5,
  "fanout_items": 20,
  "scope_hops": 5,
  "scope_nodes": 200,
  "list_nodes": 500,
  "request_retries": 2,
  "busy_retries": 2,
  "busy_retries_piece": 20,
  "creator_try": 20,
  "chain_seen": 2000,
  "chain_revisits": 20,
  "chain_work_per_minute": 100000,
  "made_people": 5,
  "grant_days": 90,
  "place_save_s": 300,
  "grants_read": 1000,
  "find_scan": 1000,
  "find_sort_nodes": 5000,
  "get_bytes": 16777216,
  "tool_get_bytes": 40000,
  "life_batch": 500,
  "life_batches": 10
 },
 "ceilings": {
  "automation_steps": 10,
  "automation_on_fail": 3,
  "request_pieces": 50,
  "for_each_nodes": 200,
  "fanout_nodes": 50
 }
}
$limits$);
INSERT INTO link (src, dst, kind) VALUES (core_all(), core_key_id('operator:limits'), 2);   -- 2 see: everyone reads the limits
SELECT core_setting_set('operator_email', to_jsonb(lower(:'email')));
\echo operator :operator
