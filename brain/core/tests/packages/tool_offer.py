"""The tools a caller is offered, found from the setups, are the ones a search of every record's text finds.
  1 for each caller of a brain with setups landed on people, on groups and on all, in several versions, by an operator and by others, with
    tools shared, hidden and ended: the same tools with the same marks, through core_declared and core_landed_tools;
  2 core_tools_moved says yes wherever the search of the text did, for every write of that history;
  3 records that only mention a tool cost nothing."""
import json, os, random, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *

w = World("core_tool_offer"); C = Checks(); J = json.dumps; rnd = random.Random(5)
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools_by_text.sql")) as f: text = f.read()
w.su.execute("SET ROLE core_owner"); w.su.execute(text)
w.su.execute("GRANT EXECUTE ON FUNCTION core_declared_by_text, core_landed_tools_by_text, core_tools_moved_by_text TO core_app"); w.su.execute("RESET ROLE")
new = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
OP = w.person(9600, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
people = [w.person(9601 + i, J({"kind": "Person", "name": "p%d" % i})) for i in range(6)]
groups = [new(people[i % 3], {"kind": "Group", "name": "g%d" % i}) for i in range(4)]
for i, g in enumerate(groups):
    w.link(people[i % 3], people[i % 3], g, MEMBER)
    for p in rnd.sample(people, 3):
        if p != people[i % 3]: w.join(people[i % 3], p, g)
setups, tools = [], []
for i in range(36):
    who = OP if i % 3 == 0 else rnd.choice(people); name = "s%d" % (i % 9)
    s = new(who, {"kind": "Setup" if i % 7 else "Collection", "name": name, "version": 1 + i // 9}); setups.append((s, who))
    for j in range(rnd.randrange(4)):
        t = new(who, {"kind": "Tool" if rnd.random() < .85 else "Note", "name": "t%d_%d" % (i, j), "is": "Tool"}); w.link(who, t, s, IN); tools.append((t, who))
        for p in rnd.sample(people + groups + [OP], 2):
            if p != who: w.act(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (p, t))
    for p in rnd.sample(people + groups, 2):
        if p != who: w.act(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (p, s))
    # landings as the installer leaves them: the landing link, and the current version of the name on that scope
    for scope in rnd.sample(people + groups + ["00000000-0000-0000-0000-000000000001"], 2):
        with w.su.transaction():
            w.su.execute("SET LOCAL session_replication_role = replica")
            w.su.execute("INSERT INTO link (src, dst, kind, by) VALUES (%s, %s, 110, %s) ON CONFLICT DO NOTHING", (scope, s, who))
            w.su.execute("INSERT INTO landed (scope, name, setup, version, by) VALUES (%s, %s, %s, %s, %s) ON CONFLICT (scope, name) DO UPDATE SET setup = EXCLUDED.setup, version = EXCLUDED.version, by = EXCLUDED.by",
                         (scope, name, s, 1 + i // 9, who))
for t, who in tools[::9]: w.act(who, "SELECT core_end(%s, 'done')", (t,))
for s, who in setups[::11]: w.act(who, "SELECT core_end(%s, 'done')", (s,))
w.su.execute("ANALYZE")

def compare(label):
    bad, n = [], 0
    for who in people + [OP]:
        for sh in (None, setups[0][0], setups[7][0]):
            a = sorted(map(str, w.run(who, "SELECT * FROM core_declared(%s)", (sh,))))
            b = sorted(map(str, [r for r in w.run(who, "SELECT * FROM core_declared_by_text(%s)", (sh,)) if json.loads(r[1])["kind"] == "Tool"]))
            n += len(b)
            if a != b: bad.append((who[-2:], len(a), len(b)))
        a = sorted(map(str, w.run(who, "SELECT * FROM core_landed_tools()"))); n += len(a)
        b = sorted(map(str, [r for r in w.run(who, "SELECT * FROM core_landed_tools_by_text()") if json.loads(r[1])["kind"] == "Tool"]))
        if a != b: bad.append((who[-2:], "landed", len(a), len(b)))
    C.add("1 %s: the same tools and marks for every caller (%d rows)" % (label, n), not bad and n > 100, bad[:4])
compare("as made")
w.run(OP, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Setup", "name": "s8", "version": 9}), setups[0][0]))
w.act(people[0], "UPDATE node SET body = body || ' ', rev = rev + 1 WHERE id = ANY (%s::uuid[])", ([t for t, _ in tools],))
compare("after edits")

for who in people: w.act(who, "INSERT INTO link (src, dst, kind) SELECT %s, id, 2 FROM node WHERE by = %s AND body LIKE '%%Note%%' LIMIT 1", (groups[0], who))
txs = [r[0] for r in w.rows("SELECT DISTINCT tx::text::numeric FROM fact WHERE source = 'core' ORDER BY 1")]
moved = [t for t in txs if w.one("SELECT core_tools_moved_by_text(%s, %s)", (t, t + 1))]
now = [t for t in txs if w.one("SELECT core_tools_moved(%s, %s)", (t, t + 1))]
only_mentions = {r[0] for r in w.rows("SELECT f.tx::text::numeric FROM fact f JOIN node_head h ON h.node = f.node WHERE f.source = 'core' AND h.kind = 'Note'")}
C.add("2 whatever may change an offer is noticed (%d of %d writes)" % (len(now), len(txs)), set(now) <= set(moved) and set(moved) - set(now) <= only_mentions and len(now) > 20, sorted(set(moved) ^ set(now))[:5])

def ms(fn, who):
    t = []
    for _ in range(9):
        t0 = time.perf_counter(); w.run(who, "SELECT * FROM %s" % fn); t.append((time.perf_counter() - t0) * 1000)
    return sorted(t)[4]
names = ("core_declared(NULL)", "core_declared_by_text(NULL)", "core_landed_tools()", "core_landed_tools_by_text()")
before = [ms(n, people[0]) for n in names]
w.run(people[0], "SELECT count(core_node_new(json_build_object('kind', 'Note', 'text', 'a word ' || i || repeat(' x', 200), 'is', 'Tool')::text)) FROM generate_series(1, 4000) i")
w.su.execute("ANALYZE node"); w.su.execute("ANALYZE node_head")
after = [ms(n, people[0]) for n in names]
print("times", {n: (round(a, 1), round(b, 1)) for n, a, b in zip(names, before, after)}, "ms: before and after 4,000 notes that mention a tool")
C.add("3 4,000 notes that mention a tool cost the offer nothing", after[0] < 2 * before[0] + 5 and after[2] < 2 * before[2] + 5, (before, after))
finish("tool_offer", C, "the tools offered are the ones a search of every text finds")
