# What the step does beyond replacing functions, for access, packages and records

Replaced as they stand: core_account_rights, core_account_in_why (access/joining.sql); permission_over (access/lost-rights.sql);
core_apply_adoptable (packages/apply.sql); core_erase_set (records/erase.sql).

New, the owner's alone, no grant to anybody:
- access/joining.sql, before core_account_rights: core_account_made(uuid, uuid), core_right_ended(uuid, uuid, smallint)
- access/lost-rights.sql, in this order: core_is_permission(uuid), before permission_over; core_sight_left(), core_sight_left_repair()

After them: `REVOKE ALL ON FUNCTION core_account_made(uuid, uuid), core_right_ended(uuid, uuid, smallint), core_is_permission(uuid),
core_sight_left(), core_sight_left_repair() FROM PUBLIC;`

The step calls neither core_sight_left nor its repair: the count is read first, and whoever runs the brain decides on the repair.

Way back: the replaced functions as they stood before, then DROP FUNCTION core_sight_left_repair(), core_sight_left(), core_is_permission(uuid),
core_right_ended(uuid, uuid, smallint), core_account_made(uuid, uuid). The step writes, changes and deletes no row. Sight that a repair ended
stays ended.
