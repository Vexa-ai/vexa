"""A kind passes to another package of the same place only once the first has given it up, and its records stay as they are (sql/packages/release/checks.sql core_release_taken)."""
from lib import *

C = Checks(); B = Brain("core_pkg_name_passes"); w = B.w
taker = lambda v="1.0.0": [release("Other", v, kind="Signal")]

B.look_then_apply([release("Loop", kind="Signal")])
mine = B.new(B.ann, {"kind": "Signal", "line": "1"})
C.add("while Loop holds the kind nobody else takes it", not went(B.apply(taker(), look=True)))

B.look_then_apply([release("Loop", "1.1.0", kind=None)])
a = B.look_then_apply(taker())
C.add("once Loop gave it up, Other takes it", went(a), a)
C.add("the record written under Loop stays as it was", B.sees(B.ann, mine) and json.loads(w.one("SELECT body FROM node WHERE id = %s", (mine,))) == {"kind": "Signal", "line": "1"})
C.add("Loop does not take it back while it is Other's", not went(B.apply([release("Loop", "1.2.0", kind="Signal")], look=True)))

finish("name_passes", C, "a kind passes to another package only once the first gave it up; its records stay")
