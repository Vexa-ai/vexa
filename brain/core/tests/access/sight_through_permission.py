"""Sight given through a permission ends with the permission. A person permits a connection; their group gets a see link on the connection's
record, with a mark that names the group and the permission. The link goes when the permission's record is ended, or a fact on it says revoked
or expired. A link without the mark, by another hand than the mark, or whose newest mark names another permission stays, and ending a record
that is no permission touches none. What was left from before is counted and ended by core_sight_left and core_sight_left_repair."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_sight_through")
P = person(w, 2, "P"); G = group(w, P, "P's own"); w.link(P, op, G, SEE)
def permission(name): return new(w, P, {"kind": "Grant", "name": name})
def target(name): return new(w, op, {"kind": "Thing", "name": name})
def mark(t, grant, by=op, **more):
    w.must(by, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'grant-sight')", (t, J(dict({"kind": "grant-sight", "group": G, "grant": grant}, **more))))
def sight(name, grant):
    """a target the group sees through the permission, marked"""
    t = target(name); w.link(op, G, t, SEE, "2099-01-01"); mark(t, grant); return t
end = lambda x, who=P: w.run(who, "SELECT core_end(%s, 'person')", (x,))
state = lambda x, s: w.must(P, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'connections')", (x, J({"kind": "grant", "state": s})))
sees = lambda t: w.may(P, t)

g = permission("ended"); t, other = sight("a", g), sight("b", permission("another"))
C.add("before: P sees both", sees(t) and sees(other))
end(g)
C.add("the permission's record is ended: its sight is gone, the other permission's stays", not sees(t) and sees(other))
for s in ("revoked", "expired"):
    g = permission(s); t = sight(s, g); state(g, "active"); before = sees(t); state(g, s)
    C.add("a fact says the permission is %s: its sight is gone" % s, before and not sees(t))
g = permission("renamed"); t = sight("c", g)
w.run(P, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s RETURNING 1", (J({"kind": "Note", "name": "renamed"}), g)); end(g)
C.add("a permission whose kind was edited and which is then ended: its sight is gone", not sees(t))

g = permission("shared by hand"); hand = target("d"); w.link(op, G, hand, SEE); end(g)
C.add("a link with no mark stays", sees(hand))
g = permission("another hand"); t = target("e"); w.link(op, P, t, CHANGE); w.link(op, G, t, SEE); mark(t, g, by=P); end(g)
C.add("a link by another hand than the mark stays", w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 2", (G, t)) == 1)
g, newer = permission("older"), permission("newer"); t = sight("f", g); mark(t, newer); end(g)
C.add("the newest mark names another permission: the end of the older one leaves the sight", sees(t))
end(newer); C.add("...and the end of the one it names takes it", not sees(t))
note = new(w, P, {"kind": "Note", "name": "no permission"}); t = sight("g", note); end(note)
C.add("the end of a record that is no permission looks for no marks", sees(t))

counted = lambda: dict(w.rows("SELECT name, faults FROM core_report.verify_report()")).get("core_sight_left_count")
left = lambda: sorted(r[0] for r in w.rows("SELECT permission::text FROM core_sight_left()"))
C.add("nothing is left to count, and the health report says 0", left() == [] and counted() == 0, (left(), counted()))
old1, old2 = permission("old, ended"), permission("old, revoked"); t1, t2 = sight("h", old1), sight("i", old2)
over, now_ = permission("old, replaced"), permission("in its place"); t3 = sight("j", over); mark(t3, now_)
lapsed = permission("old, its sight past its time"); t4 = target("k"); w.link(op, G, t4, SEE, "2001-01-01"); mark(t4, lapsed)
for tab, trg in (("node_end", "permission_ended"), ("fact", "permission_revoked")): w.su.execute("ALTER TABLE %s DISABLE TRIGGER %s" % (tab, trg))
end(old1); state(old2, "revoked"); end(over); end(lapsed)                     # as a brain that did not look for the sight then
for tab, trg in (("node_end", "permission_ended"), ("fact", "permission_revoked")): w.su.execute("ALTER TABLE %s ENABLE TRIGGER %s" % (tab, trg))
C.add("two permissions that were over before are found, not one whose place another took, nor one whose sight ran out by itself", sees(t1) and sees(t2) and not sees(t4) and left() == sorted([old1, old2]), left())
C.add("the health report says two", counted() == 2, counted())
r = w.run_owner(op, "SELECT core_sight_left_repair()")[0][0]
C.add("the repair ends the two links and no other", r == 2 and not sees(t1) and not sees(t2) and sees(t3) and sees(hand) and sees(other), r)
C.add("after the repair the health report says 0", counted() == 0, counted())
C.add("nothing is left, and a second run ends nothing", left() == [] and w.run_owner(op, "SELECT core_sight_left_repair()")[0][0] == 0, left())
for f, a in (("core_sight_end(%s)", (old1,)), ("core_is_permission(%s)", (old1,)), ("core_sight_left()", ()), ("core_sight_left_repair()", ())):
    r = w.act(P, "SELECT " + f, a); C.add("the application does not call %s" % f.split("(")[0], "permission denied" in r, r)
C.add("the record and the links agree", w.one("SELECT count(*) FROM link_replay_diff") == 0)

finish("sight_through_permission", C, "sight given through a permission ends with it", numbers, "one fresh database; acts as core_app, the repair as the owner")
