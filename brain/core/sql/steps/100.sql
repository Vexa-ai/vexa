-- deploy/migrations/100.sql - step 99 -> 100 (rules-lifts rows, 16 Dec 2026): LIFTS' two exceptions to the open fence as rows, **DATA**.
-- No core/sql changes (the ledger's hash for 100 is 99's). It writes rows, so it is rehearsed on a copy and a backup is read
-- back before it runs. It deletes no row, touches no column, overwrites nothing, and changes nobody's access: these are lift rows
-- (83-write-rule-roles.sql), read only by open_guard and only for a class listed in write_rules_enforce that a fenced caller has (open or connector, neither listed on any brain), where
-- they give exactly the answers LIFTS give today (rows that reproduce today's
-- LIFTS answers change no one's access).
--   core_write_row        lift_filing: an "in" link added by a connector session (step-up passed) into a target the connections
--                         identity holds no live see or change on, nor on a collection it is in (server.py lift_filing, held_by_identity)
--   core_write_rule_yes   lift_own_see: the four write.rule keys the record kinds' package declares, so its landing is let through (81):
--                         a see added by an open or connector session, holder the connections identity, on the caller's own record of
--                         that kind with nothing filed in or under it (server.py lifted_see). Nothing lands until that package declares them.
-- Undo: DELETE these five rows (both tables held none of them before; ON CONFLICT DO NOTHING keeps a row already there as it was).
-- from_sql: 689354044baac8d1
-- compat_min: 56
SET ROLE core_owner;
INSERT INTO core_write_row (class, kind, op, holder, dst, node_kind) VALUES
  ('connector', 5, 'add', 'any', 'unheld_by_connections', '')
ON CONFLICT DO NOTHING;
INSERT INTO core_write_rule_yes (key, words) VALUES
  ('write.rule:open:add:see:connections:KeyConnection',        'reproduces the earlier own_see lift (server.py lifted_see), no widening'),
  ('write.rule:open:add:see:connections:OAuthConnection',      'reproduces the earlier own_see lift (server.py lifted_see), no widening'),
  ('write.rule:connector:add:see:connections:KeyConnection',   'reproduces the earlier own_see lift (server.py lifted_see), no widening'),
  ('write.rule:connector:add:see:connections:OAuthConnection', 'reproduces the earlier own_see lift (server.py lifted_see), no widening')
ON CONFLICT DO NOTHING;
