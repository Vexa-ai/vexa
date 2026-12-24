"""A setup in force does not stop an erase, and an erase changes nobody else's rules.
A person who put a setup in force on themselves erases themselves. So does the maker of a setup that somebody else put in force on their own
collection: the link to the setup goes with it, what it declared stays in force there, and a newer version can follow."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_erase_landing")
kind = lambda name: {"kind": "Kind", "name": name, "shape": "Kind/2", "mode": "refuse", "fields": {"text": {"type": "string", "required": True}}}
def setup(who, name, version, *parts):
    s = new(w, who, {"kind": "Setup", "name": name, "version": version})
    for p in parts: w.link(who, new(w, who, p), s, IN)
    return s
land = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)"

# ---- on oneself
A = person(w, 2, "A")
s = setup(A, "my-tools", 1, {"kind": "Gate", "meter": "calls", "limit": 5}); w.must(A, land, (A, s))
st, rc = erase(w, A)
C.add("who put a setup in force on themselves is erased", st == "done", (st, rc))
C.add("nothing of it is left in force", w.one("SELECT count(*) FROM landed WHERE scope = %s", (A,)) == 0 and w.one("SELECT count(*) FROM node WHERE id = %s", (s,)) == 0)

# ---- on somebody else's collection
P = person(w, 3, "P"); Q = person(w, 4, "Q")
s = setup(P, "notes", 1, kind("Memo")); w.link(P, Q, s, SEE)
box = new(w, Q, {"kind": "Collection", "name": "Q's"}); w.must(Q, land, (box, s))
bad, good = {"kind": "Memo", "size": 1}, {"kind": "Memo", "text": "one"}
file_ = lambda body: w.act(Q, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (new(w, Q, body), box))
C.add("the setup decides what is filed there", file_(good) == "done" and file_(bad) != "done")
r = w.act(Q, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 110", (box, s)); C.add("nobody takes a setup out of force by a delete", r != "done", r)
w.unlink(P, Q, s, SEE)                                    # nobody else sees it any more: it goes with its maker
st, rc = erase(w, P)
C.add("its maker is erased", st == "done" and w.one("SELECT count(*) FROM node WHERE id = %s", (s,)) == 0, (st, rc))
C.add("what it declared still decides there", file_(good) == "done" and file_(bad) != "done")
n = setup(Q, "notes", 2, kind("Memo")); r = w.act(Q, land, (box, n)); C.add("a newer version follows it", r == "done", r)
r = w.act(Q, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 110", (box, n)); C.add("and is not taken out by a delete either", r != "done", r)
C.add("the record and the links agree, but for the tombstone's right on itself", all(r[0] == r[1] and erased(w, r[0]) for r in w.rows("SELECT src::text, dst::text FROM link_replay_diff")))

finish("erase_landing", C, "a setup in force does not stop its maker's erase, and stays in force for others", numbers, "one fresh database; acts as core_app")
