"""Joining a group by consent, and finding the webhooks an erase switches off, read no more when a person's history is ten times as long.
The history: a person who joined and left one group by consent many times, and of the other person: records filed in one collection,
open to the first and tied to one record, and records of their own alone, filed in a collection of their own. Each operation is counted twice, then the history grows tenfold. An operation passes when it reads no more than twice the
pages it read before, and 50. It needs pg_stat_statements in shared_preload_libraries and pg_stat_statements.track = all."""
import json, os, time
from lib import *
J = json.dumps
H = int(os.environ.get("GROWTH_H", "200")); C = Checks(); T0 = time.time()
w = World("core_consent_erase"); su = w.su; su.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9901, J({"kind": "Person", "name": "operator"})); su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
A, B = (w.person(9902 + i, J({"kind": "Person", "name": n})) for i, n in enumerate(("Ana", "Bo")))
mk = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
box, team, mine, rec = (mk(A, {"kind": k, "name": n}) for k, n in (("Collection", "box"), ("Group", "team"), ("Collection", "mine"), ("Note", "rec")))
w.link(A, A, team, MEMBER); w.link(A, team, box, SEE)
CONSENT = "INSERT INTO fact (node, body, source) VALUES (%s, jsonb_build_object('consent', 'member', 'group', %s::text, 'until', (now() + interval '1 hour')::text), 'consent')"

def grow(a, b):
    n = b - a; w.act(A, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (B, team))   # counting left B a member
    for _ in range(n // 10):                                   # B joins by consent and leaves
        w.run(B, CONSENT, (B, team)); w.run(A, "SELECT core_member_add(%s, %s)", (B, team)); w.unlink(A, B, team, MEMBER)
    ids = [x[0] for x in w.run(A, "SELECT core_node_new(json_build_object('kind', 'Card', 'n', g)::text)::text FROM generate_series(%s::int, %s::int) g", (a + 1, b))]
    w.run(A, "INSERT INTO link (src, dst, kind) SELECT x::uuid, %s, 5 FROM unnest(%s::text[]) x", (box, ids))
    w.run(A, "INSERT INTO link (src, dst, kind, until) SELECT %s, x::uuid, CASE WHEN i %% 2 = 0 THEN 2 ELSE 3 END, CASE WHEN i %% 4 < 2 THEN now() + interval '1 day' END FROM unnest(%s::text[]) WITH ORDINALITY u(x, i)", (B, ids))
    w.run(A, "INSERT INTO link (src, dst, kind) SELECT x::uuid, %s, 40 FROM unnest(%s::text[]) x", (rec, ids))
    own = [x[0] for x in w.run(A, "SELECT core_node_new(json_build_object('kind', 'Work', 'n', g)::text)::text FROM generate_series(%s::int, %s::int) g", (a + 1, b))]
    w.run(A, "INSERT INTO link (src, dst, kind) SELECT x::uuid, %s, 5 FROM unnest(%s::text[]) x", (mine, own))   # records of A's alone
    su.execute("VACUUM ANALYZE")

def consented():
    w.act(A, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (B, team)); w.run(B, CONSENT, (B, team))
OPS = {"join by consent": (consented, lambda: w.run(A, "SELECT core_member_add(%s, %s)", (B, team))),
       "join, signed": (consented, lambda: w.run(A, "SELECT core_join(%s, %s, %s, %s)", (B, team, B, A))),
       "erase hooks": (None, lambda: w.run(A, "SELECT node::text, hook FROM core_erase_hooks()"))}
STATS = """SELECT toplevel, regexp_replace(query, '\\s+', ' ', 'g'), calls, shared_blks_hit + shared_blks_read FROM pg_stat_statements s
            JOIN pg_database d ON d.oid = s.dbid WHERE d.datname = current_database() AND query NOT LIKE '%%pg_stat_statements%%'"""
def count():
    out = {}
    for name, (before, act) in OPS.items():
        for _ in range(2):                                      # the first turn fills the caches and plans
            if before: before()
            su.execute("SELECT pg_stat_statements_reset()"); act()
        rows = su.execute(STATS).fetchall()
        out[name] = (sum(r[3] for r in rows if r[0]), sorted(((r[3], r[2], r[1][:200]) for r in rows if not r[0]), reverse=True)[:4])
    return out
grow(0, H); one = count(); print("history of %d counted after %.0f s" % (H, time.time() - T0), flush=True)
grow(H, 10 * H); ten = count(); print("history of %d counted after %.0f s" % (10 * H, time.time() - T0), flush=True)
for name in OPS:
    a, b = one[name][0], ten[name][0]
    C.add("%s: %d -> %d pages" % (name, a, b), b <= 2 * a + 50, ten[name][1] if b > 2 * a + 50 else None)
finish("consent_erase", C, "joining by consent and the erase hooks read the same at %d and %d items of history" % (H, 10 * H),
       {k: [one[k][0], ten[k][0]] for k in OPS})
