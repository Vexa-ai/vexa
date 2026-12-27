"""A record's hands as rows answer the three questions an install asks of its history, as the history answers them: whether the
operator alone wrote every revision and none under an automation's cause; whether a hand outside the place edited it; how many statements
hands outside the place made on it. For a record only the package wrote, one a person edited, one an automation edited for a person, and
one with only a statement on it. And an erase leaves of the person in the rows only the tombstone's id on what it edited."""
from lc import *

w, op = world("core_hands_rows"); C = Checks()
X, Y = person(w, 3, "a person"), person(w, 4, "one who leaves")
def edit(who, n, v, cause=None):
    with As(w.su, who) as c:
        c.execute("SET LOCAL ROLE core_app")
        if cause: c.execute("SELECT set_config('core.cause', %s, true)", (J({"automation": cause, "rev": 1, "item": cause, "depth": 1}),))
        c.execute("UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Card", "v": v}), n))
recs = {name: new(w, op, {"kind": "Card", "name": name}) for name in ("package only", "a person edited", "an automation edited", "a statement only")}
for n in recs.values(): w.link(op, X, n, CHANGE); edit(op, n, 1)
edit(X, recs["a person edited"], 2)
edit(op, recs["an automation edited"], 2, cause=new(w, op, {"kind": "Automation"}))
w.run(X, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"note\": 1}', 'plain')", (recs["a statement only"],))

OLD = """SELECT core_apply_op_written(%(n)s),
  EXISTS (SELECT 1 FROM fact f WHERE f.node = %(n)s AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.edit' AND NOT core_place_hand(f.by)),
  (SELECT count(*) FROM (SELECT 1 FROM fact f WHERE f.node = %(n)s AND f.source <> 'core' AND NOT core_place_hand(f.by) LIMIT 1000) z)"""
NEW = """SELECT EXISTS (SELECT 1 FROM node m WHERE m.id = %(n)s AND m.by = core_keeper_now())
    AND EXISTS (SELECT 1 FROM node_hand h WHERE h.node = %(n)s AND h.made AND h.by = core_keeper_now())
    AND NOT EXISTS (SELECT 1 FROM node_hand h WHERE h.node = %(n)s AND (h.made OR h.edits > 0) AND (h.by <> core_keeper_now() OR h.caused > 0))
    AND (SELECT sum(h.edits) FROM node_hand h WHERE h.node = %(n)s) = (SELECT m.rev - 1 FROM node m WHERE m.id = %(n)s),
  EXISTS (SELECT 1 FROM node_hand h WHERE h.node = %(n)s AND h.edits > 0 AND NOT core_place_hand(h.by)),
  least(1000, (SELECT coalesce(sum(h.said), 0) FROM node_hand h WHERE h.node = %(n)s AND NOT core_place_hand(h.by)))"""
for name, n in recs.items():
    old, new_ = w.run_owner(op, OLD, {"n": n})[0], w.run_owner(op, NEW, {"n": n})[0]
    C.add("%s: the rows answer the three questions as the history does" % name, tuple(old) == tuple(new_), (tuple(old), tuple(new_)))

# the erase: Y made a record of its own, edited one of the operator's and made a statement on it
mine = new(w, Y, {"kind": "Card", "name": "Y's"}); P = recs["package only"]; w.link(op, Y, P, CHANGE)
edit(Y, P, 3); w.run(Y, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"note\": 2}', 'plain')", (P,))
C.add("before the erase: Y's hand on the record is an edit and a statement", w.rows("SELECT edits, said FROM node_hand WHERE node = %s AND by = %s", (P, Y)) == [(1, 1)])
st, _ = erase(w, Y)
C.add("the erase is done", st == "done", st)
C.add("after it: on the record that stays, Y's id is the tombstone's, with its edit and no statement",
      w.rows("SELECT made, edits, caused, said FROM node_hand WHERE node = %s AND by = %s", (P, Y)) == [(False, 1, 0, 0)])
C.add("no other row of Y's is left: nothing made, nothing said, no row of a record that went",
      w.one("SELECT count(*) FROM node_hand WHERE by = %s AND (made OR said > 0) AND node <> %s", (Y, Y)) == 0
      )
C.add("both tables agree with the history after the erase", w.one("SELECT core_node_now_check() + core_node_hand_check()") == 0,
      w.rows("SELECT what, count(*) FROM core_node_hand_diff() GROUP BY 1"))
C.add("no row of either table is left of a record the erase took",
      w.one("SELECT count(*) FROM node_now w WHERE NOT EXISTS (SELECT 1 FROM node x WHERE x.id = w.node)") == 0
      and w.one("SELECT count(*) FROM node_hand h WHERE NOT EXISTS (SELECT 1 FROM node x WHERE x.id = h.node)") == 0)
w.run_owner(op, "INSERT INTO node_now (node, first_by) VALUES (%s, %s)", (mine, op))
w.run_owner(op, "INSERT INTO node_hand (node, by, said) VALUES (%s, %s, 1)", (mine, op))
C.add("a row whose record is gone is a fault the checks count, and the repair takes it away",
      w.one("SELECT core_node_now_check()") == 1 and w.one("SELECT core_node_hand_check()") == 1
      and w.run_owner(op, "SELECT core_node_now_repair()")[0][0] >= 1 and w.one("SELECT core_node_now_check() + core_node_hand_check()") == 0)
finish("hands_rows", C, "a record's hands answer as its history does")
