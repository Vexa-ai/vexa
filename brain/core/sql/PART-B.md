# What the step does beyond replacing functions, for the health report

It comes after what PART-A.md says: the report reads core_sight_left(), which is made there.

Replaced as it stands: core_report.verify_report() (operating/report.sql). Its owner, SECURITY DEFINER, search_path and grants stay as they are:
core_verify may run it, PUBLIC may not.

New, the owner's alone, no grant to anybody, made before the report is replaced:
- packages/declarations.sql, after core_declarations: core_declared_left_count()

After it: `REVOKE ALL ON FUNCTION core_declared_left_count() FROM PUBLIC;`

In access/decision.sql core_change_end stands above the comment on the laws now, no longer inside it. The function is the same: the step does
nothing for it.

The report has two more rows, numbers to look at and no faults (their names end in _count):
- core_declared_left_count: rights a declaration gave that still stand and that no declaration in force names. It reads core_declared_right
  once, and for each row one link and one maker by their keys, and the account declarations. It reads no history.
- core_sight_left_count: permissions that are over while sight given through them still stands. It reads the grant-sight facts through the
  index on a fact's kind, and for each mark its newest one, its link, and the permission's end and facts, each by an index.

Way back: core_report.verify_report() as it stood before, then DROP FUNCTION core_declared_left_count(), before the way back of PART-A.md. The
step writes, changes and deletes no row, and the report changes none.
