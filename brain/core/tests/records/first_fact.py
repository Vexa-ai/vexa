"""Was a record made by the write that asks? core_made_here (records/nesting.sql) and search_grant (reading/index-words.sql) read it from the
record's first fact. Here every link that is written or taken away also asks the longer way, by the record's creation wherever it stands
(first_fact.sql), and refuses the write where the answers, or the lock really taken, differ. Who: an owner, a member of the group, somebody
with a lasting change, an outsider and the operator. What: a new record alone, with its filing and with grants in one write; a record that was
there, filed, moved, shared, taken back; the same for one with 10,000 facts, one with 10,000 facts and no creation among them, and a write
that itself records thousands of facts. Then the cost: a few pages for each of them."""
import json, os, time
from lib import *

su, app = fresh_db("core_first_fact"); w = World("core_first_fact", su, app); C = Checks()
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "first_fact.sql")) as f: su.execute(f.read())
A, B, D, X, OP = (w.person(9950 + i, n) for i, n in enumerate(("owner", "member", "helper", "outsider", "operator")))
su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
mk = lambda who, t: w.run(who, "SELECT core_node_new(%s)::text", (json.dumps({"kind": "Card", "t": t}),))[0][0]
G, BOX, BOX2 = mk(A, "group"), mk(A, "box"), mk(A, "box 2"); w.join(A, B, G); w.link(A, D, BOX, CHANGE); w.link(A, G, BOX2, CHANGE)

def many(n, creation=True):
    """a record of the owner's with n more facts, its creation among the first few or gone"""
    r = mk(A, "facts %d" % n)
    w.run(A, "INSERT INTO fact (node, body, source) SELECT %s, jsonb_build_object('kind', 'note', 'n', g), 'plain' FROM generate_series(1, %s) g", (r, n))
    if not creation:
        su.execute("ALTER TABLE fact DISABLE TRIGGER fact_no_change")
        su.execute("DELETE FROM fact WHERE node = %s AND body->>'op' = 'node.create'", (r,))
        su.execute("ALTER TABLE fact ENABLE TRIGGER fact_no_change")
    return r

LINK, GONE = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", "DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s"
OLD = {"1 fact more": many(1), "100 facts": many(100), "10,000 facts": many(10000), "10,000 facts and no creation": many(10000, False)}
for name, r in OLD.items():
    acts = [("shared", A, LINK, (B, r, SEE)), ("lent", A, LINK, (D, r, CHANGE)), ("filed", A, LINK, (r, BOX, IN)),
            ("unfiled by the helper", D, GONE, (r, BOX, IN)), ("taken back", A, GONE, (B, r, SEE))]
    got = [(what, w.act(who, q, p)) for what, who, q, p in acts]
    C.add("%s: shared, lent, filed, unfiled, taken back" % name, all(g == "done" for _, g in got), got)
    no = [w.act(X, LINK, p) for p in ((X, r, SEE), (r, BOX, IN))]
    C.add("%s: an outsider is refused as before" % name, all(g.startswith("refused") and "first_fact" not in g for g in no), no)
for who, name, box in ((A, "owner", BOX), (B, "member", BOX2), (D, "helper", BOX), (OP, "operator", None)):
    with As(w.app, who) as c:
        r = c.execute("SELECT core_node_new(%s)::text", (json.dumps({"kind": "Card", "t": "new"}),)).fetchone()[0]
        if box: c.execute(LINK, (r, box, IN))
        c.execute(LINK, (A if who != A else B, r, SEE))
        c.execute("INSERT INTO fact (node, body, source) SELECT %s, jsonb_build_object('kind', 'note', 'n', g), 'plain' FROM generate_series(1, 3000) g", (r,))
        c.execute(LINK, (X, r, SEE))
        mine = c.execute("SELECT count(*) FROM link WHERE dst = %s", (r,)).fetchone()[0]
    C.add("a new record by the %s, filed and shared in one write, also after 3,000 facts of its own" % name, mine >= 3, mine)
w.unlink(A, D, BOX, CHANGE)
n, here, there, lock, free = w.rows("SELECT count(*), count(*) FILTER (WHERE here), count(*) FILTER (WHERE NOT here), count(*) FILTER (WHERE locks), count(*) FILTER (WHERE NOT locks) FROM asked")[0]
C.add("both answers came up, of both questions", min(here, there, lock, free) >= 4, dict(links=n, here=here, there_before=there, locked=lock, not_locked=free))

def first(r):
    """the blocks touched, the index and the rows read for a record's first fact, as the functions ask for it"""
    plan = node = w.one("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT f.tx FROM fact f WHERE f.node = %s ORDER BY f.id LIMIT 1", (r,))[0]["Plan"]
    while node.get("Plans"): node = node["Plans"][0]
    return plan["Shared Hit Blocks"] + plan["Shared Read Blocks"], node.get("Index Name"), node["Actual Rows"]
su.execute("ANALYZE fact")
for name, r in OLD.items():
    blocks, index, seen = first(r)
    t0 = time.monotonic(); [su.execute("SELECT core_made_here(%s)", (r,)) for _ in range(200)]; ms = (time.monotonic() - t0) * 5
    C.add("%s: one fact is read, over the primary key" % name, index == "fact_pkey" and seen == 1 and blocks <= 8 and ms < 3, "%s, %s blocks, %.2f ms" % (index, blocks, ms))
su.close(); app.close()
finish("first_fact", C, "the first fact of a record says whether this write made it: %d links asked both ways" % n, {"links": n}, "core/sql; acts run as core_app")
