"""What a version drops counts for nothing until a version brings it back: its tool and its declaration go, its kind is closed to new records (decided 10: rows only).
Versions 1 and 4 bring all three; 2 and 3 drop them. A person's record written under version 1 stays, whatever the version."""
from lib import *

C = Checks(); B = Brain("core_pkg_version_drops")
full = lambda v: [release("Drop", v, kind="Dk", field="n", decl="sensor:droptest")]
bare = lambda v: [release("Drop", v, kind=None, tool=False)]

for v, rel, brings in (("1.0.0", full, True), ("2.0.0", bare, False), ("3.0.0", bare, False), ("4.0.0", full, True)):
    a = B.look_then_apply(rel(v))
    if v == "1.0.0": kept = B.new(B.ann, {"kind": "Dk", "n": 1})
    tool = "drop_note" in B.tools(B.ann)
    decl = "sensor:droptest" in B.declared(B.ann)
    shaped = B.w.act(B.ann, "SELECT core_node_new(%s)", (J({"kind": "Dk", "n": 2}),)) == "seen"
    C.add("version %s: the tool, the declaration and the kind %s" % (v, "hold" if brings else "count for nothing"),
          went(a) and (tool, decl, shaped) == (brings,) * 3, (a, tool, decl, shaped))
    C.add("version %s: the record written under version 1 stays and its writer sees it" % v, B.sees(B.ann, kept))

finish("version_drops", C, "what a version drops counts for nothing until it is brought back")
