-- core/bootstrap.sql · the first operator, named by email at install: it becomes the first member
-- of operator:group (this replaces the earlier identity id).
-- Run once by core/install.sh and deploy/bin/migrate on a fresh install, right after core/sql, with psql -v email=<address>.
-- Creates exactly the owner, "all" and the operator's group (step 54: the empty brain is only its owner; operator
-- rights are that group's): the operator's person node (a new id, made here), "all", and the operator's node at key operator:group
-- (core_key_id('operator:group') with the operator as caller), the operator their creator (the database writes the creator's
-- `change`), the group holding `see` on itself and the operator its first member; core_operator_id; and the core setting
-- operator_email (lowercase, checked by core_setting_set as the operator, so a bad address refuses the whole install). Nothing
-- else: no worker identity (the worker makes its own at its first start: core_worker_ensure, 54-worker-id.sql), no first-sign-in
-- path. What a package needs (its groups, its pages, what it declares) it brings itself and lands on "all". Refuses on a brain that
-- holds any node. Written by core_app through the rules (core_node_self, core_node_key, core_setting_set), except "all", whose id is
-- fixed for every brain: the owner writes that one row, the caller still the operator. Prints the operator's id.
\set ON_ERROR_STOP 1
SELECT gen_random_uuid() AS operator \gset
BEGIN;
SET LOCAL ROLE core_app;
DO $$ BEGIN IF EXISTS (SELECT 1 FROM node) THEN RAISE EXCEPTION 'bootstrap: the brain already holds nodes; the first operator is named once, on a fresh install'; END IF; END $$;
SELECT set_config('core.caller', (:'operator')::uuid::text, true);
SELECT core_node_self('{"kind":"Person","first_operator":true}');
SET LOCAL ROLE core_owner;
INSERT INTO node (id, body) VALUES ('00000000-0000-0000-0000-000000000001', 'all');
INSERT INTO core_operator_id (id) VALUES ((:'operator')::uuid) ON CONFLICT DO NOTHING;   -- step 15: the one definition of the operator
SET LOCAL ROLE core_app;
SELECT core_node_key('operator:group', E'{\n "kind": "Group",\n "name": "Operator"\n}\n');   -- byte for byte seeds/operator/group.json
INSERT INTO link (src, dst, kind) VALUES (core_key_id('operator:group'), core_key_id('operator:group'), 2);
INSERT INTO link (src, dst, kind) VALUES ((:'operator')::uuid, core_key_id('operator:group'), 1);   -- the operator named at install is the group's first member
SELECT core_setting_set('operator_email', to_jsonb(lower(:'email')));
COMMIT;
\echo operator :operator
