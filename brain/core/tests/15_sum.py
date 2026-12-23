"""core_sum (core/sql/36-sum.sql, schema step 26): the balance is derived, never stored.
The sum of one numeric field over the nodes linked to an Holder counts ONLY what the ledger group linked, created and last wrote,
and only what the caller may see. A Grant-shaped node a outsider makes and links to their own Holder is never summed; nor is a
group-made Grant the outsider linked, edited, or one a outsider made and a member later linked. Every number is compared with a
sum done in this file from the nodes it wrote."""
import json
from lib import *

su, app = fresh_db("core_sum"); w = World("core_sum", su, app); C = Checks()
PART_OF = 109                                     # an item -part_of-> its holder

B = w.person(9001, "ledger admin")               # creates the ledger group: holds change on it
M = w.person(9002, "ledger automation")          # a member of the ledger group (the automation identity's place)
X = w.person(9003, "outsider")
Y = w.person(9004, "another outsider")
Z = w.person(9005, "a stranger")
G = w.node(B, 9100, json.dumps({"kind": "Group", "name": "ledger"}))
w.join(B, M, G)
A = w.node(B, 9101, json.dumps({"kind": "Holder", "outsider": "X"}))
w.link(B, X, A, SEE)                              # the outsider sees their Holder, may not change it
w.link(B, M, A, SEE)                              # a link of another kind needs change on its source and sight of its target
w.link(B, Y, A, SEE)                              # (Y: a second person shown this Holder)

n = [9200]
def rec(by, kind, v, see=(X,), field="v"):
    n[0] += 1; b = {"kind": kind}
    if v is not None: b[field] = v
    nid = w.node(by, n[0], json.dumps(b))
    for s in see: w.link(by, s, nid, SEE)
    return nid
def part_of(by, nid): w.link(by, nid, A, PART_OF)
def S(caller, of=None, field="v", grp=G, k=PART_OF, outward=False, x=A):
    r = w.run(caller, "SELECT total, counted, skipped FROM core_sum(%s, %s::smallint, %s, %s, %s, %s)", (x, k, outward, field, grp, of))
    return (int(r[0][0]), r[0][1], r[0][2]) if r else None

# the ledger group's records
c1 = rec(M, "Grant", 2000); part_of(M, c1)       # a first grant
c2 = rec(B, "Grant", 5000); part_of(B, c2)       # an admin's correction: B holds change on the group
h1 = rec(M, "Entry", 55); part_of(M, h1)         # a plain entry
h2 = rec(M, "Entry", 92); part_of(M, h2)         # a larger entry
h3 = rec(M, "Entry", None); part_of(M, h3)       # no value
h4 = rec(M, "Entry", 0); part_of(M, h4)          # needs reconciliation: 0
# f2 (security review): a sum over a group the caller may not see answers nothing, so it can
# never tell whether someone is in that group
C.add("REFUSED: no row while the outsider may not see the ledger group (membership is never answered about a hidden group)",
      S(X, "Grant") is None, S(X, "Grant"))
C.add("...the same for a second person who sees the Holder but not the group", S(Y, "Grant") is None, S(Y, "Grant"))
w.link(B, X, G, SEE)                              # the outsider is shown the ledger group: from here its sums answer
C.add("the ledger group's Grants sum, as the outsider: 2000 + 5000", S(X, "Grant") == (7000, 2, 0), S(X, "Grant"))
C.add("the ledger group's Entries sum: 55 + 92 + 0; the Entry with no value is skipped, never guessed", S(X, "Entry") == (147, 3, 1), S(X, "Entry"))

# what must never count
x1 = rec(X, "Grant", 1000000); part_of(X, x1)
C.add("REFUSED: a Grant-shaped node the outsider made and linked to their own Holder is never summed", S(X, "Grant") == (7000, 2, 0), S(X, "Grant"))
x2 = rec(M, "Grant", 300000); w.link(M, X, x2, CHANGE); part_of(X, x2)
C.add("REFUSED: a group-made Grant the outsider linked themselves (link.by not in the group)", S(X, "Grant") == (7000, 2, 0), S(X, "Grant"))
x3 = rec(X, "Grant", 400000); w.link(X, M, x3, CHANGE); part_of(M, x3)
C.add("REFUSED: a Grant the outsider made, linked by a group member (created outside the group)", S(X, "Grant") == (7000, 2, 0), S(X, "Grant"))
x4 = rec(M, "Grant", 100); part_of(M, x4); w.link(M, X, x4, CHANGE)
C.add("a group Grant counts while the group wrote its current revision", S(X, "Grant") == (7100, 3, 0), S(X, "Grant"))
w.must(X, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (json.dumps({"kind": "Grant", "v": 900000}), x4))
C.add("REFUSED: once the outsider edits it (node.by outside the group) it stops counting", S(X, "Grant") == (7000, 2, 0), S(X, "Grant"))
x5 = rec(Y, "Grant", 777, see=(X,)); part_of(Y, x5)
C.add("REFUSED: another outsider's node linked to this Holder", S(X, "Grant") == (7000, 2, 0), S(X, "Grant"))
x6 = rec(M, "Grant", "5000"); part_of(M, x6)
C.add("a field that is not a JSON number is skipped and counted as skipped", S(X, "Grant") == (7000, 2, 1), S(X, "Grant"))
C.add("REFUSED: summing with another group named (the outsider's own) counts only that group's", S(X, "Grant", grp=X) == (1000000, 1, 0), S(X, "Grant", grp=X))

# what the caller may see
hid = rec(M, "Grant", 9, see=()); part_of(M, hid)
C.add("a group Grant the outsider may not see is not in the outsider's sum", S(X, "Grant") == (7000, 2, 1), S(X, "Grant"))
# review core-fg #1: a member who may not see the group is answered nothing, so no member can probe who else is in it
C.add("REFUSED: a member who may not see the group gets no row (membership alone never answers)", S(M, "Grant") is None, S(M, "Grant"))
w.link(B, M, G, SEE)                              # the automation identity is shown its group (its package grants that)
C.add("...and is in the sum of a member who sees the group and the Grant (its creator; the admin's Grant is not granted to it)",
      S(M, "Grant") == (2009, 2, 1), S(M, "Grant"))
C.add("no row for a caller who may not see the Holder", S(Z, "Grant") is None, S(Z, "Grant"))
C.add("REFUSED: naming a group the caller may not see answers nothing, even over a visible Holder (no membership oracle)",
      S(X, "Grant", grp=Y) is None, S(X, "Grant", grp=Y))
C.add("no row with no caller", S(None, "Grant") is None)
C.add("no row over grant kinds (member, see, change)", all(S(B, "Grant", k=k) is None for k in (1, 2, 3)))
C.add("outward over the same links from the Holder finds nothing (they point at it)", S(X, "Grant", outward=True) == (0, 0, 0), S(X, "Grant", outward=True))
C.add("without a kind: Grants and Entries of the group, as the outsider", S(X) == (7147, 5, 2), S(X))

# independent: the same sum from the rows this file knows, read as the owner
want = 0
for r in su.execute("SELECT n.id::text, n.body, n.by::text, l.by::text, cr.holder::text FROM link l JOIN node n ON n.id = l.src JOIN core_creator cr ON cr.node = n.id"
                    " WHERE l.dst = %s AND l.kind = %s", (A, PART_OF)).fetchall():
    b = json.loads(r[1]); grp = {B, M, G}
    if r[2] in grp and r[3] in grp and r[4] in grp and r[0] != hid and b.get("kind") == "Grant" and isinstance(b.get("v"), int): want += b["v"]
C.add("the outsider's Grant sum equals the one computed here from the links, writers and creators", S(X, "Grant")[0] == want, (S(X, "Grant"), want))

# the application role may not run the membership test on its own
C.add("core_in_group is not the application's to call", w.act(X, "SELECT core_in_group(%s, %s)", (M, G)).startswith("refused"))
su.close(); app.close()
finish("15_sum", C, "core_sum counts only what the ledger group linked, created and last wrote, and the caller may see; a outsider-made Grant is never summed",
       {}, "core/sql at step 26; one Holder, 13 records; core_app through rules, record and walls")
