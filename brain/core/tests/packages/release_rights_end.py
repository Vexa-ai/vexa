"""A right a release gives stands while a release at that place gives it, and ends with the first that does not (sql/packages/release/rights.sql);
a right given by hand on the same record stays. A missing row closes, never opens (decided 3)."""
from lib import *

C = Checks(); B = Brain("core_pkg_release_rights_end"); w = B.w
may_change = lambda me, n: w.run(me, "SELECT core_may_change(%s)", (n,))[0][0]

board = {"key": "collection:board/shared", "body": {"kind": "Collection", "name": "shared"}, "grants": EVERYONE + [{"kind": "change", "holder": ALL}]}
plain = dict(board, grants=EVERYONE)

B.look_then_apply([release("Board", "1.0.0", extra=[board])]); shared = B.id("collection:board/shared")
C.add("the release gives everyone change on its collection", may_change(B.ann, shared) and may_change(B.bob, shared))

w.link(B.op, B.bob, shared, CHANGE)
B.look_then_apply([release("Board", "1.1.0", extra=[plain])])
C.add("the next version that does not give it takes it back", not may_change(B.ann, shared))
C.add("the right given by hand stays", may_change(B.bob, shared))
C.add("the record itself stays, seen by everyone", B.sees(B.ann, shared))

B.look_then_apply([release("Board", "1.2.0", extra=[board])])
C.add("a version that gives it again gives it again", may_change(B.ann, shared))

finish("release_rights_end", C, "a right a release gave ends with the release that no longer gives it; one given by hand stays")
