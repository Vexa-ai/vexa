"""find_reads_search_doc: a find with words gives the same answer from the search table as from the old index, and the setting is a
working switch that only the operator turns, and only once the table's fill is done.
A brain of about 6,000 invented records, held by their writers, shared with others, filed in collections, given to a group, some ended.
300 finds of every shape (a kind, one word or two, inside a collection, held by a group, ended ones, sorted by a field, a page further,
a word nobody has) by five callers are asked with the setting off and again with it on: the same rows, in the same order."""
import random
from lib import *

DB = "core_find_switch"; w = World(DB); su = w.su; C = Checks(); random.seed(5)
OP = bootstrap(DB, "operator@find-switch.example")
people = [w.person(100 + i, "person %d" % i) for i in range(40)]
callers = people[:5]
boxes = [w.node(people[i % 5], 50 + i, "box %d" % i) for i in range(6)]
group = w.node(people[0], 40, "team")
N = 6000

# SETUP ONLY: records, ties, a group and ends written with the triggers off, as a brain whose rows were made before the table
su.execute("SET session_replication_role = replica"); su.execute("SELECT set_config('core.caller', %s, false)", (ALL,))
su.execute("""CREATE TEMP TABLE r AS SELECT core_new_id() AS id, (%s::uuid[])[1 + (g %% 40)] AS by, g,
                json_build_object('kind', CASE WHEN g %% 3 = 0 THEN 'Note' ELSE 'Task' END, 'n', (g * 7919) %% 1000,
                  'text', CASE WHEN g %% 2 = 0 THEN 'half ' ELSE '' END || CASE WHEN g %% 500 = 0 THEN 'rare ' ELSE '' END ||
                  (SELECT string_agg('word' || floor(exp(random() * ln(300)))::int, ' ') FROM generate_series(1, 12) WHERE g > 0))::text AS body
              FROM generate_series(1, %s) g""", (people, N))
su.execute("INSERT INTO node (id, body, by) SELECT id, body, by FROM r ORDER BY g")
su.execute("INSERT INTO link (src, dst, kind) SELECT by, id, 3 FROM r")
su.execute("""INSERT INTO link (src, dst, kind) SELECT DISTINCT p, r.id, 2 FROM r, LATERAL (SELECT (%s::uuid[])[1 + ((r.g * 7 + i) %% 40)] p
              FROM generate_series(1, CASE WHEN r.g %% 9 = 0 THEN 6 WHEN r.g %% 5 = 0 THEN 2 ELSE 0 END) i) x WHERE p <> r.by""", (people,))
su.execute("INSERT INTO link (src, dst, kind) SELECT id, (%s::uuid[])[1 + (g %% 6)], 5 FROM r WHERE g %% 4 = 1", (boxes,))
su.execute("INSERT INTO closure (node, kind, anc, paths) SELECT id, 5, (%s::uuid[])[1 + (g %% 6)], 1 FROM r WHERE g %% 4 = 1", (boxes,))
su.execute("INSERT INTO link (src, dst, kind) SELECT %s, id, CASE WHEN g %% 2 = 0 THEN 2 ELSE 3 END FROM r WHERE g %% 11 = 0", (group,))
for p in callers[:3]:
    su.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (p, group))
    su.execute("INSERT INTO closure (node, kind, anc, paths) VALUES (%s, 1, %s, 1)", (p, group))
for i, b in enumerate(boxes):
    for p in callers:
        if p != people[i % 5]: su.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2) ON CONFLICT DO NOTHING", (p, b))
su.execute("INSERT INTO node_end (node, fact, reason, at, seq, by) SELECT id, 0, 'person', now(), 0, by FROM r WHERE g % 13 = 0")
su.execute("SET session_replication_role = DEFAULT")
su.execute("TRUNCATE search_doc, search_doc_fill"); su.execute("SELECT core_search_repair()"); su.execute("ANALYZE")
su.execute("SELECT set_config('core.caller', '', false)")   # the fill below is called as the server calls it, with no caller

def setting(v): su.execute("INSERT INTO core_setting (key, value) VALUES ('find_reads_search_doc', %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (v,))
def turn(caller, v): return w.act(caller, "SELECT core_setting_set('find_reads_search_doc', %s::jsonb)", (v,))

# ---- the switch: only the operator, only after the fill
C.add("a person who is not the operator cannot turn it", turn(callers[0], "true").startswith("refused: only the operator"))
C.add("the operator cannot turn it on before the fill is done", "fill is done" in turn(OP, "true"))
while w.one("SELECT core_search_doc_fill(1000)") is not None: pass
C.add("the fill ends and its check is 0", w.one("SELECT core_search_doc_check()") == 0)
C.add("it ships off", not w.one("SELECT core_find_doc_on()"))
C.add("the operator turns it on, and find reads the table", turn(OP, "true") == "seen" and w.one("SELECT core_find_doc_on()"))
C.add("the operator turns it off again, and find reads the old index", turn(OP, "false") == "seen" and not w.one("SELECT core_find_doc_on()"))

# ---- 300 finds, asked off and on
word_pool = ["half", "rare", "word1", "word2", "word5", "word40", "word200", "nobodyhas"]
seqs = [r[0] for r in su.execute("SELECT seq FROM node ORDER BY seq").fetchall()]
rnd, asks = random.Random(17), []
while len(asks) < 300:
    who = rnd.choice(callers); kind = rnd.choice([None, None, "Note", "Task"])
    ws = " ".join(rnd.sample(word_pool, rnd.choice([1, 1, 2])))
    inside = held = hk = None; r_ = rnd.random()
    if r_ < 0.2: inside = rnd.choice(boxes)
    elif r_ < 0.35: held, hk = group, rnd.choice([None, 2, 3])
    ended = rnd.random() < 0.25; up = rnd.random() < 0.3
    if rnd.random() < 0.3:
        asks.append(("sorted", who, (kind, ws, inside, held, hk, ended, "n", up, rnd.choice([5, 20]))))
    else:
        below = rnd.choice(seqs) if rnd.random() < 0.3 else None
        asks.append(("find", who, (kind, ws, inside, held, hk, ended, below, up, rnd.choice([5, 20, 50]), rnd.choice([30, 200, 2000]))))

def ask(a):
    fn, who, p = a
    try:
        if fn == "find":
            return [tuple(map(str, x)) for x in w.run(who, "SELECT id, seq FROM core_find(%s, %s, NULL, %s, %s, %s::smallint, %s, %s, %s, %s, %s)", p)]
        kind, ws, inside, held, hk, ended, f, up, lim = p
        rows = w.run(who, """SELECT id, seq, h, e, v FROM core_find_sorted(%s, %s, NULL, %s, %s, %s::smallint, %s, %s, NULL, NULL, NULL, NULL, %s, %s, 5000)""",
                     (kind, ws, inside, held, hk, ended, f, up, lim))
        if rows:                                   # a page further, from the place the last row gives
            x = rows[-1]
            rows += w.run(who, """SELECT id, seq, h, e, v FROM core_find_sorted(%s, %s, NULL, %s, %s, %s::smallint, %s, %s, %s, %s, %s, %s, %s, %s, 5000)""",
                          (kind, ws, inside, held, hk, ended, f, x[2], x[3], x[4], x[1], up, lim))
        return [tuple(map(str, x)) for x in rows]
    except Exception as e:
        return "refused: " + str(e).split("\n")[0][:100]

setting("false"); off = [ask(a) for a in asks]
setting("true"); C.add("the table is read for these finds", w.one("SELECT core_find_doc_on()")); on = [ask(a) for a in asks]
setting("false")
differ = [(a[0], str(a[1])[-4:], a[2], len(x) if isinstance(x, list) else x, len(y) if isinstance(y, list) else y)
          for a, x, y in zip(asks, off, on) if x != y]
answered = sum(1 for x in off if isinstance(x, list) and x)
C.add("300 finds by five callers give the same rows in the same order, off and on (%d answered rows, %d refused alike)"
      % (answered, sum(1 for x in off if isinstance(x, str))), not differ, differ[:3])
C.add("a word nobody has answers nothing either way", all(x in ([], ) or isinstance(x, str) or not x
      for a, x in zip(asks, on) if "nobodyhas" in a[2][1]))
C.add("a person may not call the fill, whose answer counts records", w.act(callers[0], "SELECT core_search_doc_fill(10)").startswith("refused"))
C.add("the operator may", w.act(OP, "SELECT core_search_doc_fill(10)") == "seen")
finish("find_switch", C, "300 finds, %d differ between the old index and the search table" % len(differ),
       dict(records=N, finds=len(asks), answered=answered, differ=len(differ)), "5 callers of 40 people, 6 collections, a group, 1 in 13 ended")
