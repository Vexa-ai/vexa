"""The names a landing keeps beside landed (landed_name) go with what an erase removes, and only with that.
  1 a person who put a package in force on themselves is erased: no row of landed_name names them, in any uuid column it has
  2 a package landed at a group that stays by the person who goes: its names go with its landing
  3 the same package landed at another group by somebody who stays: its names stay"""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_erase_landed_name")
land = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)"
def setup(who, name, kinds, tools): return new(w, who, {"kind": "Setup", "name": name, "version": 1, "kinds": kinds, "tools": tools})
cols = [r[0] for r in w.rows("SELECT attname FROM pg_attribute WHERE attrelid = 'public.landed_name'::regclass AND atttypid = 'uuid'::regtype AND attnum > 0 AND NOT attisdropped")]
naming = lambda x: sum(w.one("SELECT count(*) FROM landed_name WHERE %s = %%s" % c, (x,)) for c in cols)
names = lambda scope: w.rows("SELECT package, sort, name FROM landed_name WHERE scope = %s ORDER BY 1, 2, 3", (scope,))

# ---- 1
A = person(w, 2, "A")
w.must(A, land, (A, setup(A, "Mine", ["Memo"], ["note"])))
C.add("1 a landing on oneself keeps its names", names(A) == [("Mine", "Kind", "Memo"), ("Mine", "tool", "note")], names(A))
st, rc = erase(w, A); C.add("1 its maker is erased", st == "done", (st, rc))
C.add("1 no row names the erased person, in any uuid column", cols and naming(A) == 0, (cols, naming(A)))

# ---- 2 and 3
P, Q, R = person(w, 3, "P"), person(w, 4, "Q"), person(w, 5, "R")
G, H = group(w, P, "stays"), group(w, R, "other")
w.link(P, Q, G, CHANGE)   # P made the group and lands at it (a lent change right lets nobody land: access/decision.sql); Q's change keeps it
r = w.act(P, land, (G, setup(P, "Pack", ["Card"], ["deal"]))); C.add("2 the one who goes lands a package at a group", r == "done", r)
r = w.act(R, land, (H, setup(R, "Pack", ["Card"], ["deal"]))); C.add("3 the same package at another group, landed by another", r == "done", r)
held = [("Pack", "Kind", "Card"), ("Pack", "tool", "deal")]
C.add("2 both keep their names", names(G) == held and names(H) == held, (names(G), names(H)))
st, rc = erase(w, P); C.add("2 the one who landed it is erased", st == "done", (st, rc))
C.add("2 its landing's names go with it", names(G) == [] and w.one("SELECT count(*) FROM landed WHERE scope = %s", (G,)) == 0, names(G))
C.add("3 the names landed by another stay", names(H) == held and w.one("SELECT count(*) FROM landed WHERE scope = %s", (H,)) == 1, names(H))
C.add("no row names the erased person", naming(P) == 0)

finish("erase_landed_name", C, "an erase takes the kept names of what it removes, and no others", numbers, "one fresh database; acts as core_app")
