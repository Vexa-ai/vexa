"""Sight given through a permission ends with the permission. A person permits a connection; their group gets a see link on the connection's
record that names the permission (link.via). The link goes when the permission's record is ended or erased, or a fact on it says revoked or
expired. A link that names no permission stays, and the permission a link names is never changed. Nothing but the link says it: no other row can
be missing and leave the sight standing."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_sight_through")
P = person(w, 2, "P"); G = group(w, P, "P's own"); w.link(P, op, G, SEE)
def permission(name): return new(w, P, {"kind": "Grant", "name": name})
def target(name): return new(w, op, {"kind": "Thing", "name": name})
def sight(name, grant, until="2099-01-01"):
    """a target the group sees through the permission"""
    t = target(name); w.must(op, "INSERT INTO link (src, dst, kind, until, via) VALUES (%s, %s, 2, %s, %s)", (G, t, until, grant)); return t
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
C.add("a link that names no permission stays", sees(hand))
g = permission("named once"); t = sight("f", g)
C.add("the permission a link names is not changed, not even by who may change the record",
      w.act(op, "UPDATE link SET via = NULL WHERE src = %s AND dst = %s AND kind = 2", (G, t)).startswith("refused")
      and w.one("SELECT via::text FROM link WHERE src = %s AND dst = %s AND kind = 2", (G, t)) == g)
note = new(w, P, {"kind": "Note", "name": "no permission"}); t = sight("g", note); end(note)
C.add("a link that names a record that is no permission ends with that record as well: it can only take sight", not sees(t))

for f, a in (("core_sight_end(%s::uuid[])", ([note],)),):
    r = w.act(P, "SELECT " + f, a); C.add("the application does not call %s" % f.split("(")[0], "permission denied" in r, r)

C.add("the record and the links agree", w.one("SELECT count(*) FROM link_replay_diff") == 0)

finish("sight_through_permission", C, "sight given through a permission ends with it", numbers, "one fresh database; acts as core_app, the repair as the owner")
