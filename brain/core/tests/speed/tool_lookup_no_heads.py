"""The tools a caller is offered cost the same before the fill of the heads as after it (core/sql/packages/tools.sql). A brain moved from
an older version holds many records with no head until the fill reaches them; a look-up of tools must not read them.
  1 core_declared and core_landed_tools answer the same before the fill and after it, for a person and for the operator;
  2 before the fill each reads at most twice the buffers it reads after it, a few hundred more, and once each old record whose text the kind
    index cannot read, whatever the number of old records.
  3 with FILED records that are no tool filed in one setup in force, core_landed_tools answers the same and reads at most twice the buffers, 300 more.
OLD_RECORDS old records (400,000 unless set), one in a hundred with an escape in its text that the kind index cannot read, one in fifty
naming a tool in its text, one in a thousand written by the operator; half of the setups and tools have no head either."""
import json, os, random, re, statistics, time
from lib import *

w = World("core_tool_lookup_no_heads"); C = Checks(); J = json.dumps; rnd = random.Random(17)
OLD = int(os.environ.get("OLD_RECORDS", "400000"))
new = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
OP = w.person(9700, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
people = [w.person(9701 + i, J({"kind": "Person", "name": "p%d" % i})) for i in range(4)]
groups = [new(people[i], {"kind": "Group", "name": "g%d" % i}) for i in range(2)]
for i, g in enumerate(groups):
    w.link(people[i], people[i], g, MEMBER)
    for p in people:
        if p != people[i]: w.join(people[i], p, g)
made = []
for i in range(18):
    who = OP if i % 3 == 0 else rnd.choice(people); name = "s%d" % (i % 6)
    s = new(who, {"kind": "Setup" if i % 5 else "Collection", "name": name, "version": 1 + i // 6}); made.append(s)
    for j in range(3):
        t = new(who, {"kind": "Tool", "name": "t%d_%d" % (i, j)}); w.link(who, t, s, IN); made.append(t)
        w.act(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (ALL, t))
    w.act(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (ALL, s))
    if i % 4:                                   # landed as the installer leaves it: the landing link, and the current version on that scope
        for scope in (ALL, rnd.choice(groups)):
            with w.su.transaction():
                w.su.execute("SET LOCAL session_replication_role = replica")
                w.su.execute("INSERT INTO link (src, dst, kind, by) VALUES (%s, %s, 110, %s) ON CONFLICT DO NOTHING", (scope, s, who))
                w.su.execute("INSERT INTO landed (scope, name, setup, version, by) VALUES (%s, %s, %s, %s, %s) ON CONFLICT (scope, name) DO UPDATE"
                             " SET setup = EXCLUDED.setup, version = EXCLUDED.version, by = EXCLUDED.by", (scope, name, s, 1 + i // 6, who))

# old records, written before heads were kept: no trigger runs, so none gets a head
with w.su.transaction():
    w.su.execute("SET LOCAL session_replication_role = replica")
    w.su.execute("""INSERT INTO node (id, body, by)
        SELECT gen_random_uuid(), CASE WHEN g %% 100 = 0 THEN '{"kind": "K' || g %% 60 || '", "name": "a smile \\ud83d\\ude00 ' || g || '"}'
                                       WHEN g %% 50 = 1 THEN '{"kind": "Note", "text": "the Tool of ' || g || '"}'
                                       ELSE '{"kind": "K' || g %% 60 || '", "name": "old ' || g || '"}' END,
               CASE WHEN g %% 1000 = 0 THEN %s::uuid ELSE %s::uuid END   -- one in a thousand the operator's, the rest a person's
          FROM generate_series(1, %s) g""", (OP, people[3], OLD))
w.su.execute("DELETE FROM node_head WHERE node = ANY (%s::uuid[])", (made[::2],))
w.su.execute("DELETE FROM core_setting WHERE key = 'node_head_filled'")
w.su.execute("VACUUM ANALYZE")
without = w.one("SELECT count(*) FROM node n WHERE NOT EXISTS (SELECT 1 FROM node_head h WHERE h.node = n.id)")
unread = w.one("SELECT count(*) FROM node n WHERE strpos(n.body, 'ud83d') > 0 AND NOT EXISTS (SELECT 1 FROM node_head h WHERE h.node = n.id)")


def look(who, sql):
    """(sorted answer, median ms of 5, buffers of one more)"""
    with As(w.app, who) as c:
        rows = sorted(map(str, c.execute(sql).fetchall()))
        ms = []
        for _ in range(5):
            begun = time.perf_counter(); c.execute(sql).fetchall(); ms.append((time.perf_counter() - begun) * 1000)
        plan = "\n".join(r[0] for r in c.execute("EXPLAIN (ANALYZE, BUFFERS) " + sql).fetchall())
    m = re.search(r"Buffers: shared hit=(\d+)(?: read=(\d+))?", plan)
    return rows, round(statistics.median(ms), 1), int(m.group(1)) + int(m.group(2) or 0) if m else None


ASKED = [(name, who, sql) for name, who in (("a person", people[1]), ("the operator", OP))
         for sql in ("SELECT * FROM core_declared(NULL)", "SELECT * FROM core_landed_tools()")]
before = {(n, s): look(who, s) for n, who, s in ASKED}
w.su.execute("SELECT core_node_head_repair()")
w.su.execute("INSERT INTO core_setting (key, value) VALUES ('node_head_filled', 'true')")
w.su.execute("ANALYZE")
after = {(n, s): look(who, s) for n, who, s in ASKED}

numbers = {"old_records": OLD, "without_head": without, "unread_by_the_index": unread}
for n, who, s in ASKED:
    f = s.split()[3].split("(")[0]
    (a, ma, ba), (b, mb, bb) = before[(n, s)], after[(n, s)]
    numbers["%s %s" % (f, n)] = {"ms_before": ma, "ms_after": mb, "buffers_before": ba, "buffers_after": bb, "rows": len(b)}
    C.add("1 %s for %s: the same %d rows before the fill as after it" % (f, n, len(b)), a == b and len(b) > 0, (len(a), len(b)))
    C.add("2 %s for %s: before the fill at most twice the buffers after it, 300 more and one for each of %d records the index cannot read" % (f, n, unread),
          ba is not None and bb is not None and ba <= 2 * bb + 300 + unread, numbers["%s %s" % (f, n)])
C.add("the old records had no head before the fill", without >= OLD, without)

FILED = min(OLD, 50000)
busy = w.one("SELECT setup::text FROM landed WHERE scope = %s ORDER BY setup LIMIT 1", (ALL,))
with w.su.transaction():
    w.su.execute("SET LOCAL session_replication_role = replica")
    w.su.execute("""INSERT INTO link (src, dst, kind, by) SELECT h.node, %s, 5, %s FROM node_head h WHERE h.kind ~ '^K[0-9]+$' ORDER BY h.node LIMIT %s
        ON CONFLICT DO NOTHING""", (busy, OP, FILED))
w.su.execute("VACUUM ANALYZE link")
for n, who, s in ASKED:
    if "core_landed_tools" not in s: continue
    (b, mb, bb), (c, mc, bc) = after[(n, s)], look(who, s)
    numbers["core_landed_tools %s, %d records in one setup" % (n, FILED)] = {"ms": mc, "buffers": bc, "rows": len(c)}
    C.add("3 core_landed_tools for %s: %d records that are no tool in one setup change neither the rows nor what it reads" % (n, FILED),
          c == b and bc is not None and bc <= 2 * bb + 300, (len(b), len(c), bb, bc))
w.su.close(); w.app.close()
finish("tool_lookup_no_heads", C, "tools offered before the fill of %d heads cost what they cost after it" % without, numbers,
       "%d old records, half of the setups and tools without a head" % OLD)
