"""How long the reads take that grow with a brain: one made-up brain, the same on every version of the core, each read as the median of 15.
  python speed/reads.py [records]     prints one line of JSON; a refused read is given as its code
A brain of 60,000 notes: a member who sees most of them through a group, a newcomer who sees 30, 300 setups with 8 tools each of which 20 are
landed on the group, and a Type that lists the field the notes are sorted by."""
import json, os, statistics, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *

N = int(sys.argv[1]) if len(sys.argv) > 1 else 60000
w = World("core_speed_reads"); J = json.dumps
new = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
OP = w.person(9500, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
MEMBER_, NEWCOMER = w.person(9501, J({"kind": "Person", "name": "member"})), w.person(9502, J({"kind": "Person", "name": "newcomer"}))
team = new(OP, {"kind": "Group", "name": "team"}); w.link(OP, OP, team, MEMBER); w.join(OP, MEMBER_, team)
box = new(OP, {"kind": "Collection", "name": "box"}); w.link(OP, team, box, SEE)
w.run(OP, "SELECT core_node_key('type:Note', %s)", (J({"kind": "Type", "name": "Note", "list_orders": ["due"]}),))
t0 = time.time()
for lo in range(0, N, 5000):
    w.run(OP, """WITH n AS (SELECT core_node_new(json_build_object('kind', CASE WHEN i %% 15 = 0 THEN 'Card' ELSE 'Note' END, 'name', 'note ' || i, 'is', 'Tool',
                   'due', to_char(timestamptz '2026-01-01' + i * interval '7 minutes', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'), 'text', repeat('word ', 40))::text) AS id FROM generate_series(%s::int, %s::int) i)
                 SELECT count(*) FROM n""", (lo, lo + 4999))
with w.su.transaction():
    ids = [r[0] for r in w.su.execute("SELECT id::text FROM node WHERE body LIKE '%word word%' ORDER BY seq")]
for lo in range(0, N, 5000): w.must(OP, "INSERT INTO link (src, dst, kind) SELECT n, %s, 5 FROM unnest(%s::uuid[]) n", (box, [i for k, i in enumerate(ids[lo:lo + 5000]) if k % 10]))
w.must(OP, "INSERT INTO link (src, dst, kind) SELECT %s, n, 2 FROM unnest(%s::uuid[]) n", (NEWCOMER, ids[::N // 30]))
for i in range(300):
    s = new(OP, {"kind": "Setup", "name": "s%d" % i, "version": 1})
    w.run(OP, "WITH t AS (SELECT core_node_new(json_build_object('kind', 'Tool', 'name', 't' || i, 'text', repeat('x ', 1500))::text) AS id FROM generate_series(1, 8) i) SELECT count(*) FROM t")
    w.must(OP, "INSERT INTO link (src, dst, kind) SELECT id, %s, 5 FROM node WHERE by = %s ORDER BY seq DESC LIMIT 8", (s, OP))
    if i % 15 == 0:
        w.link(OP, team, s, SEE)
        with w.su.transaction():
            w.su.execute("SET LOCAL session_replication_role = replica")
            w.su.execute("INSERT INTO link (src, dst, kind, by) VALUES (%s, %s, 110, %s)", (team, s, OP))
            w.su.execute("INSERT INTO landed (scope, name, setup, version, by) VALUES (%s, %s, %s, 1, %s)", (team, "s%d" % i, s, OP))
for _ in range(400):
    q = w.run(None, "SELECT queued FROM core_search_drain(500, 2000)")
    if w.one("SELECT count(*) FROM search_pending") == 0 and w.one("SELECT NOT EXISTS (SELECT 1 FROM sort_kind WHERE NOT done)"): break
w.su.execute("VACUUM ANALYZE"); made = time.time() - t0

SORT = "SELECT count(*) FROM core_find_sorted(%s, NULL, %s::jsonb, NULL, NULL, NULL, false, %s, NULL, NULL, NULL, NULL, false, 51, 5000)"
day = J({"all": [{"path": "record.due", "op": "ge", "value": "2026-01-10T00:00:00Z"}, {"path": "record.due", "op": "lt", "value": "2026-01-11T00:00:00Z"}]})
# a list cut short counts one more: its last line says where it stopped
READS = {"notes by last write": (SORT, ("Note", None, None)), "notes by a listed field": (SORT, ("Note", None, "due")), "cards by last write (4,000 of them)": (SORT, ("Card", None, None)),
         "notes due on one day": ("SELECT count(*) FROM core_find('Note', NULL, %s::jsonb, NULL, NULL, NULL, false, NULL, false, 51, 5000)", (day,)),
         "tools offered": ("SELECT count(*) FROM core_declared(NULL)", ()), "tools landed": ("SELECT count(*) FROM core_landed_tools()", ())}
def took(who, sql, p):
    t = []
    for _ in range(15):
        t0 = time.perf_counter()
        try: n = w.run(who, sql, p)[0][0]
        except psycopg.Error as e: return e.sqlstate
        t.append((time.perf_counter() - t0) * 1000)
    return [round(statistics.median(t), 1), n]
out = {name: {who: took(p, *r) for who, p in (("member", MEMBER_), ("newcomer", NEWCOMER))} for name, r in READS.items()}
print(J({"records": N, "made in s": round(made), "ms, rows": out}))
