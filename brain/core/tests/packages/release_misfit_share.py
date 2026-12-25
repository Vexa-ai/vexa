"""A write in one call stops at the misfits a person is asked about (sql/packages/release.sql, core_apply, only_these): more than a tenth of a
kind's records do not fit, or none does. It counts all that `fit` counts, so also the records an erase left that nobody may change, which are
said and not marked.
  1 one in nine, that nobody may mark: refused, unless misfits are named or the look was read
  2 one in ten: it goes in, says the record and marks nothing
  3 what is sent again changes nothing, and is refused for nothing
  4 one that would be marked is refused however few they are, as before
  5 a kind that takes none of its records; and the other packages of the request wait with it"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from release_checks import *

EVERY = ["new", "changed", "gone", "gains", "loses"]      # what an installer names when it writes in one call


def main():
    B = Brain("core_release_misfit_share"); w, op = B.w, B.op
    group = B.node(op, "operator:group", {"kind": "Group", "name": "operators"}); B.write(op, [{"op": "link", "src": op, "dst": group, "kind": "member"}])
    gone = w.person(9970, J({"kind": "Person", "name": "p9"})); left = B.node(gone, "left", {"kind": "Note"})
    B.write(gone, [{"op": "link", "src": op, "dst": left, "kind": "see"}, {"op": "link", "src": B.people[1], "dst": left, "kind": "see"}]); st, _ = erase_self(w, gone)
    C.add("0 a record that nobody may change", st == "done" and w.one("SELECT core_erase_locked(%s)", (left,)), st)
    notes = [B.node(op, "note:%d" % i, {"kind": "Note", "title": "t"}) for i in range(8)]

    def fit(ver):
        """(records, misfits) of Note, as a look says them"""
        a = B.apply([package(ver=ver)]); return [(f["records"], f["misfits"]) for f in a["fit"] if f["kind"] == "Note"][0]
    asked = lambda n: n[1] > 0.10 * n[0]                   # the installer's own rule, on the same numbers
    stopped = lambda a: isinstance(a, tuple) and a[:2] == ("23514", "apply_not_only_these") and a[2].endswith(": misfits")

    # ---- 1
    n, was = fit("1.0.0"), B.last(); a = B.apply([package()], only=EVERY)
    C.add("1 one in nine is refused, and nothing is written", n == (9, 1) and asked(n) and stopped(a) and B.last() == was, (n, a[:3] if isinstance(a, tuple) else a))
    a = B.put([package()]); C.add("1 what was looked at goes in", isinstance(a, dict) and [m["stage"] for m in a["marked"]] == ["passed by"] and not says_of(w, left), a)

    # ---- 3
    was = B.last(); a = B.apply([package()], only=EVERY); C.add("3 sent again it changes nothing and is not refused", isinstance(a, dict) and not a["changes"] and B.last() == was, a)

    # ---- 1, a next version, and 2
    a = B.apply([package(ver="1.0.1")], only=EVERY); C.add("1 the next version is refused too", stopped(a), a[:3] if isinstance(a, tuple) else a)
    a = B.apply([package(ver="1.0.1")], only=EVERY + ["misfits"]); C.add("1 it goes in with misfits named", isinstance(a, dict), a)
    notes.append(B.node(op, "note:8", {"kind": "Note", "title": "t"})); n = fit("1.0.2"); a = B.apply([package(ver="1.0.2")], only=EVERY)
    C.add("2 one in ten goes in, is said and not marked", n == (10, 1) and not asked(n) and isinstance(a, dict) and [m["record"] for m in a["marked"]] == [left] and not says_of(w, left), (n, a))

    # ---- 4
    odd = B.node(op, "odd", {"kind": "Note"}); [B.node(op, "more:%d" % i, {"kind": "Note", "title": "t"}) for i in range(20)]
    n = fit("1.0.3"); a = B.apply([package(ver="1.0.3")], only=EVERY); C.add("4 two in thirty-one, one of them to be marked: refused as before", n == (31, 2) and not asked(n) and stopped(a), (n, a[:3] if isinstance(a, tuple) else a))
    a = B.put([package(ver="1.0.3")]); C.add("4 and marked when it was looked at", isinstance(a, dict) and says_of(w, odd) == 1, a)

    # ---- 5
    n = [B.node(op, "slip:%d" % i, {"kind": "Slip", "n": "x"}) for i in range(3)]
    slip = lambda ver: package(ver=ver, more=[{"key": "type:Slip", "body": {"kind": "Type", "name": "Slip", "strict": True, "fields": {"n": {"type": "string", "max": 0}}}, "links": [{"kind": "in", "dst_key": "setup:notes/" + ver}], "grants": [SEE_ALL, OPERATORS]}])
    a = B.apply([slip("1.0.4")], only=EVERY); C.add("5 a kind that takes none of its three records is refused", stopped(a) and [(f["records"], f["misfits"]) for f in a[3]["fit"] if f["kind"] == "Slip"] == [(3, 3)], a[:3] if isinstance(a, tuple) else a)
    was = B.last(); a = B.apply([package("Tasks"), slip("1.0.4")], only=EVERY); C.add("5 a package beside it does not go in either", stopped(a) and B.last() == was, a[:3] if isinstance(a, tuple) else a)
    a = B.apply([package("Tasks")], only=EVERY); C.add("5 and goes in alone", isinstance(a, dict) and len(a["changes"]) == 8, a)


def says_of(w, n): return w.one("SELECT count(*) FROM fact WHERE node = %s AND body->>'kind' = 'substrate'", (n,))


if __name__ == "__main__":
    main(); finish("release_misfit_share", C, "a write in one call stops at the misfits a person is asked about")
