# What the step does beyond replacing functions, second round

access/joining.sql, in this order:
- new table core_declared_node (node uuid PRIMARY KEY), row level security on, no policy and no grant to anybody, as core_declared_right.
  No key to node: core_erase_self takes its rows out.
- new core_account_mark(text): SECURITY DEFINER, `REVOKE ALL ... FROM PUBLIC`, `GRANT EXECUTE ... TO core_app`. It is in api_may.json and in
  the contract sql.v1.
- new core_operator_was(uuid): the owner's alone, `REVOKE ALL ... FROM PUBLIC`.
- core_account_made(uuid, uuid) as it stands now: plpgsql, the owner's alone.

records/erase.sql: core_erase_self(text) as it stands now (one DELETE more).

access/lost-rights.sql: core_sight_left() as it stands now.
packages/declarations.sql: core_declared_left_count() as it stands now.
packages/apply.sql: core_apply_diff(text, jsonb) as it stands now.

No row is written, changed or deleted by the step. The table is empty after it: records made before it are told by core_account_made's older
test, and only those that sign-in or the pass makes from then on have a mark.

An older API beside this database: it calls nothing new. Its sign-in makes the records as before, without a mark, so they are told as those from
before the step. This API on an older database: core_account_mark is not there, the record is made without it. compat_min stays 56.
A brain made new has the table and the functions from sql/, and every declared record in it is marked.

Way back: every replaced function as it stood before, then DROP FUNCTION core_account_mark(text), core_operator_was(uuid), DROP TABLE
core_declared_node. The marks are lost with the table: a marked record that got neither a right nor a filing in the write that made it is then
left alone by later passes. This API goes on without the function.
