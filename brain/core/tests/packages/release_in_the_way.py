"""A release with anything in its way writes nothing, and its answer names every reason at once, not only the first (sql/packages/release/checks.sql).
  taken: a kind another package in force owns; older: a version below the one in force; a package beside them in the same call waits with them."""
from lib import *

C = Checks(); B = Brain("core_pkg_in_the_way"); w = B.w
nodes = lambda: w.one("SELECT count(*) FROM node")
reasons = lambda a: sorted({x["what"] for x in a.get("in_the_way", [])}) if isinstance(a, dict) else a

C.add("a package with the kind Signal goes in", went(B.look_then_apply([release("Loop", "1.0.0", kind="Signal")])))

taker = release("Other", kind="Signal")
a = B.apply([taker], look=True)
C.add("taken: another package asking for the same kind is told so", reasons(a) == ["taken"], a)

older = release("Loop", "0.9.0", kind="Signal")
both = B.apply([taker, older], look=True)
C.add("two reasons in one call are both named", reasons(both) == ["older", "taken"], both)

before = nodes(); r = B.apply([taker, older])
C.add("a write of it is refused and writes nothing", refused(r) and nodes() == before, (r, before, nodes()))

beside = release("Beside", kind="Card", field="x")
r = B.apply([taker, beside])
C.add("a package beside it in the same call does not go in either", refused(r) and not B.has("setup:beside/1.0.0"), r)
C.add("alone it goes in", went(B.look_then_apply([beside])) and B.has("setup:beside/1.0.0"))

finish("release_in_the_way", C, "a release in somebody's way writes nothing and says all that is in the way")
