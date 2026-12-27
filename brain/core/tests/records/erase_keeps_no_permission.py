"""No package keeps a person's permission, connection or credential when that person deletes themselves, whatever it declares: these are kinds the
core itself writes. A kind of the package's own that it declares erase.keep stays, as before."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_erase_keeps_no_permission")
P = person(w, 2, "P"); Q = person(w, 3, "Q")
CORE = ("Grant", "Connection", "Credential")
s = new(w, op, {"kind": "Setup", "name": "books", "version": 1})
for k in CORE + ("Account",):
    w.link(op, new(w, op, {"kind": "Kind", "name": k, "shape": "Kind/2", "mode": "warn", "fields": {"plan": {"type": "string"}}}), s, IN)
    w.link(op, new(w, op, {"kind": "GlobalDeclaration", "shape": "GlobalDeclaration/1", "key": "erase.keep:" + k, "value": True}), s, IN)
r = w.act(op, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (ALL, s))
C.add("the package declares all four kinds kept", r == "done" and w.one("SELECT count(*) FROM landed_decl WHERE starts_with(key, 'erase.keep:')") == 4, r)

own = lambda who: {k: new(w, who, {"kind": k, "plan": "monthly"}) for k in CORE + ("Account",)}
mine, theirs = own(P), own(Q)
there = lambda x: w.one("SELECT count(*) FROM node WHERE id = %s", (x,)) == 1
C.add("before: all are there", all(there(x) for x in list(mine.values()) + list(theirs.values())))
st, rc = erase(w, P)
C.add("P is deleted", st == "done", (st, rc))
for k in CORE: C.add("P's record of kind %s went with them" % k, not there(mine[k]))
C.add("the record of the package's own kind stays, with no link to P", there(mine["Account"])
      and w.one("SELECT count(*) FROM link WHERE (src = %s AND dst = %s) OR (dst = %s AND src = %s)", (P, mine["Account"], P, mine["Account"])) == 0)
C.add("another person's records stay", all(there(x) for x in theirs.values()))

finish("erase_keeps_no_permission", C, "a person's permissions, connections and credentials go with them", numbers, "one fresh database; acts as core_app")
