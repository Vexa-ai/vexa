"""What a package keeps for its books stays when a person deletes themselves, with no link to them: a record of a kind it declares erase.keep, and
what is filed in a collection of its own. The same record of a kind that is not declared goes. The person's budget, a limit and counts, goes."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_erase_kept")
P = person(w, 2, "P"); Q = person(w, 3, "Q"); A = new(w, op, {"kind": "Identity", "name": "keeps the books"})
G = new(w, op, {"kind": "Group", "name": "books"}); w.mk(op, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (A, G)); w.link(op, G, G, SEE)
kind = lambda name: {"kind": "Kind", "name": name, "shape": "Kind/2", "mode": "warn", "fields": {"plan": {"type": "string"}}}
s = new(w, op, {"kind": "Setup", "name": "books", "version": 1})
for part in (kind("Account"), kind("Draft"), {"kind": "GlobalDeclaration", "shape": "GlobalDeclaration/1", "key": "erase.keep:Account", "value": True}):
    w.link(op, new(w, op, part), s, IN)
r = w.act(op, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (ALL, s)); C.add("the package declares that its accounts are kept", r == "done", r)

rec = lambda k, body: w.run(A, "SELECT id::text FROM core_node_space_key(%s, %s, %s)", (G, k, J(body)))[0][0]
box = rec("charges", {"kind": "Collection", "name": "charges"})
def books(who, n):                            # as the package's automation writes them: one account a person, each charge filed in its collection
    acc, draft = rec("account:%d" % n, {"kind": "Account", "plan": "monthly"}), rec("draft:%d" % n, {"kind": "Draft", "plan": "monthly"})
    ch = [rec("charge:%d:%d" % (n, i), {"kind": "Charge", "account": acc, "cents": 100 * i}) for i in (1, 2, 3)]
    for c in ch: w.link(A, c, box, IN)
    for x in [acc, draft] + ch: w.link(A, who, x, SEE)
    w.run(A, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'books')", (acc, J({"balance_cents": 600})))
    bud = w.run(op, "SELECT id::text FROM core_node_key(%s, %s)", ("node-budget:" + who, J({"kind": "Budget", "of": who})))[0][0]
    w.link(op, who, bud, SEE); w.run(op, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", (bud, J({"meter": "nodes", "limit": 50})))
    return acc, draft, ch, bud
acc, draft, ch, bud = books(P, 1); books(Q, 2)
kept = [acc] + ch
bodies = lambda: w.rows("SELECT id::text, body FROM node WHERE id = ANY (%s::uuid[]) ORDER BY id", (kept,))
facts = lambda: w.rows("SELECT node::text, body::text FROM fact WHERE node = ANY (%s::uuid[]) AND source = 'books'", (kept,))
b0, f0 = bodies(), facts()
C.add("before: P sees the account and the three charges", all(w.may(P, x) for x in kept) and len(b0) == 4)

st, rc = erase(w, P)
C.add("P is deleted", st == "done", (st, rc))
C.add("the account and each charge are there, word for word, with the balance", bodies() == b0 and facts() == f0 and len(f0) == 1)
C.add("no link of theirs names P any more", w.one("SELECT count(*) FROM link WHERE (src = %s AND dst = ANY (%s::uuid[])) OR (dst = %s AND src = ANY (%s::uuid[]))", (P, kept, P, kept)) == 0)
C.add("nor does their text", not any(P in b for _, b in bodies()))
C.add("who keeps the books still reads and changes them", all(w.may(A, x) and changes(w, A, x) for x in kept))
C.add("the charges are still filed in the collection", w.one("SELECT count(*) FROM link WHERE src = ANY (%s::uuid[]) AND dst = %s AND kind = 5", (ch, box)) == 3)
gone = lambda n: w.one("SELECT count(*) FROM node WHERE id = %s", (n,)) == 0
C.add("a record of a kind that is not declared went, and so did the budget", gone(draft) and gone(bud))

finish("erase_kept", C, "the books stay when a person deletes themselves, unlinked", numbers, "one fresh database; acts as core_app")
