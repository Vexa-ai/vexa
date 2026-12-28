"""A made table agrees with the truth it is made from after every release (decided 13): core_setup_name_check() counts no row that differs,
through a new package, a new version, a version that drops a name, and a name passed to another package."""
from lib import *

C = Checks(); B = Brain("core_pkg_made_tables")
differ = lambda: B.w.one("SELECT core_setup_name_check()")

steps = [("a new package", [release("Loop")]), ("a new version", [release("Loop", "1.1.0")]),
         ("a version that drops its kind and tool", [release("Loop", "2.0.0", kind=None, tool=False)]),
         ("another package takes the kind", [release("Other", kind="Signal")])]
for what, rel in steps:
    a = B.look_then_apply(rel)
    C.add("%s: the setup names agree with the setups" % what, went(a) and differ() == 0, (a, differ()))

finish("made_tables_agree", C, "the setup names a release leaves agree with the setups, after every release")
