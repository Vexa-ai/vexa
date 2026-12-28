"""A kind in force shapes every write of its records (sql/packages/kinds.sql): in refuse mode a record that misses a field is refused with
the code 23514 and a body that meets it is written; in warn mode the write goes on and one shape.warn names the miss, once for the same miss."""
from lib import *

C = Checks(); B = Brain("core_pkg_kind_shapes"); w = B.w
make = lambda body: w.act(B.ann, "SELECT core_node_new(%s)", (J(body),))

B.look_then_apply([release("Loop", kind="Signal", field="line")])
r = make({"kind": "Signal"})
C.add("refuse: a Signal without its line is refused, naming the kind", r.startswith("refused") and "Signal" in r, r)
C.add("refuse: a Signal with its line is written", make({"kind": "Signal", "line": "1"}) == "seen")
C.add("an edit that takes the line away is refused too",
      w.act(B.ann, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Signal"}), B.new(B.ann, {"kind": "Signal", "line": "2"}))).startswith("refused"))

warn = release("Soft", kind="Hint", field="why"); warn["records"][1]["body"]["mode"] = "warn"
B.look_then_apply([warn])
n = B.new(B.ann, {"kind": "Hint"})
warns = lambda: w.one("SELECT count(*) FROM fact WHERE node = %s AND body->>'op' = 'shape.warn'", (n,))
C.add("warn: the write goes on and one warning names the miss", warns() == 1, warns())
w.run(B.ann, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Hint"}), n))
C.add("warn: the same miss again warns no more", warns() == 1, warns())

finish("kind_shapes_writes", C, "a kind in force shapes every write of its records")
