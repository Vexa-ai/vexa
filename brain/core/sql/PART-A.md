# What the step does beyond replacing functions, for access, packages and records

Replaced as they stand: core_account_rights, core_account_in_why (access/joining.sql).

New, before core_account_rights in the step: core_account_made(uuid, uuid), core_right_ended(uuid, uuid, smallint). The owner's alone: after
them `REVOKE ALL ON FUNCTION core_account_made(uuid, uuid), core_right_ended(uuid, uuid, smallint) FROM PUBLIC;` and no grant.
Way back: the two replaced functions as they stood before, then DROP FUNCTION of the two new ones. No row is written, changed or deleted.
