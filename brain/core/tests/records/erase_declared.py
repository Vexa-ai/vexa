"""The marks of declared rights go with what an erase deletes. core_declared_right has no key to node, so the erase takes them out itself:
those on a record of the erased person's own that nobody else reads, and those held by a group that goes with them. Another person's marks stay.
The same goes for core_declared_node, the marks of the records themselves."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_erase_declared")
P = person(w, 2, "P"); Q = person(w, 3, "Q")
seed = lambda key: w.run(op, "SELECT id::text FROM core_node_key(%s, %s)", ("group:" + key, J({"kind": "Group", "name": key})))[0][0]
TEAM, BASE = seed("team"), seed("base")
w.mk(op, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (new(w, op, {"kind": "Identity", "name": "keeps the calendars"}), BASE))   # only an automation is in it
def calendar(who):
    g = w.run(who, "SELECT id::text FROM core_node_key(%s, %s)", ("account-group:" + who, J({"kind": "Group", "name": "Account"})))[0][0]
    w.link(who, who, g, MEMBER)
    with As(w.app, who) as x:                                                    # as sign-in: the node and its rights in one transaction
        n = x.execute("SELECT id::text FROM core_node_space_key(%s, 'calendar', %s)", (g, J({"kind": "Calendar"}))).fetchone()[0]
        x.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (BASE, n, SEE))
    return n
E, EQ = calendar(P), calendar(Q)
w.su.execute("INSERT INTO core_declared_node VALUES (%s), (%s)", (E, EQ))     # both made by a declaration; the mark's own rules are in access/account_rights_once.py
made = lambda n: w.one("SELECT count(*) FROM core_declared_node WHERE node = %s", (n,))
H = group(w, P, "P's own")                                                  # a group only P is in: it goes with P
apply_ = lambda who, *rights: w.run(op, "SELECT core_account_rights(%s, %s::jsonb)", (who, J([{"key": "calendar", "rights": rights}])))[0][0]
marks = lambda col, x: w.one("SELECT count(*) FROM core_declared_right WHERE %s = %%s" % col, (x,))

n = apply_(P, {"group": H, "kind": "see"}) + apply_(Q, {"group": "group:team", "kind": "see"}, {"group": H, "kind": "see"})
C.add("the declarations give three rights, each marked", n == 3 and marks("node", E) == 1 and marks("node", EQ) == 2 and marks("holder", H) == 2, n)
r, _ = erase(w, P)
C.add("P is erased", r == "done" and erased(w, P), r)
C.add("P's calendar is deleted", w.one("SELECT count(*) FROM node WHERE id = %s", (E,)) == 0)
C.add("an erased record: no mark on it is left", marks("node", E) == 0)
C.add("nor the mark of the record itself, and Q's stays", made(E) == 0 and made(EQ) == 1)
C.add("the group that went with P is deleted", w.one("SELECT count(*) FROM node WHERE id = %s", (H,)) == 0)
C.add("an erased holder: no mark it holds is left", marks("holder", H) == 0)
C.add("Q's mark of the team stays", w.one("SELECT count(*) FROM core_declared_right WHERE node = %s AND holder = %s", (EQ, TEAM)) == 1)
C.add("no mark names a record that is not there", w.one("SELECT count(*) FROM core_declared_right d WHERE NOT EXISTS (SELECT 1 FROM node n WHERE n.id = d.node) OR NOT EXISTS (SELECT 1 FROM node n WHERE n.id = d.holder)") == 0)

finish("erase_declared", C, "the marks of declared rights go with what an erase deletes", numbers,
       "one fresh database; the pass as the operator, the erase as the API runs it, through core_app")
