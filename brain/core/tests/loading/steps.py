"""A brain that moved step by step is the same as a new one, and what people had is still there.

A brain at step 118 (brain-at-118.sql.gz) gets a small company, then every later step of the ledger, each in one transaction as migrate
applies it. Afterwards
  1 its tables, functions, rights and rules have the digest of a new brain, and beside them only what steps/leftovers names;
  2 the rows a new brain is born with are the same;
  3 every record, link and fact is unchanged, and who sees and who may change each record has not moved;
  4 the tables made from the truth agree with it, those filled late too; that fill waits for its switch, and can be taken back;
  5 it goes on being written to and read."""
import gzip, json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from lib import *
from harness import psql
from files import ledger

FIRST = 118
MOVED, NEW = "core_steps_moved", "core_steps_new"
BORN_WITH = ("core_reserved_source", "core_setting", "core_write_row", "core_write_rule_yes")
C = Checks()


def digest(db):
    r = subprocess.run([sys.executable, os.path.join(REPO, "shared", "checks", "gates", "schema.py"), dsn(db)], capture_output=True, text=True)
    if r.returncode: raise RuntimeError(r.stderr)
    return json.loads(r.stdout)

def differences(a, b): return ["%s %s" % (k, n) for k in a if isinstance(a[k], dict) for n in {**a[k], **b[k]} if a[k].get(n) != b[k].get(n)]
def rows(w, table): return sorted(r[0] for r in w.rows("SELECT to_jsonb(t)::text FROM %s t" % table))

def brain_at_118():
    adm = connect("spike"); adm.execute("DROP DATABASE IF EXISTS %s WITH (FORCE)" % MOVED); adm.execute("CREATE DATABASE %s" % MOVED); adm.close()
    with gzip.open(os.path.join(HERE, "brain-at-118.sql.gz"), "rt") as f: psql(f.read(), db=MOVED)
    return World(MOVED, connect(MOVED), app_conn(MOVED))

def company(w):
    """five people; a team, a folder the team sees, notes in it and beside it, one ended, one whose right to it has a time"""
    w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
    people = [w.person(n, json.dumps({"kind": "Person", "name": "person %d" % n})) for n in range(1, 6)]
    anna, ben = people[0], people[1]
    team = w.node(ben, 20, json.dumps({"kind": "Group", "name": "Team"})); folder = w.node(ben, 21, json.dumps({"kind": "Collection", "name": "Folder"}))
    w.link(ben, team, folder, SEE)
    w.link(ben, ben, team, MEMBER); w.join(ben, anna, team); w.join(ben, people[2], team)
    notes = [w.node(people[n % 5], 100 + n, json.dumps({"kind": "Note", "name": "Note %d" % n, "pages": n})) for n in range(40)]
    notes += [w.node(ben, 200, "not json"), w.node(ben, 201, json.dumps({"name": "no kind"}))]
    for n in range(1, 40, 5): w.link(ben, notes[n], folder, IN)
    w.link(anna, people[4], notes[0], CHANGE, "2100-01-01"); w.link(ben, people[3], notes[1], SEE)
    w.run(anna, "SELECT core_end(%s, %s)", (notes[5], "done"))
    return people

def older(w):
    """as in a brain older than these indexes: some records have no head row, and a Type lists a field to sort by that no index holds yet"""
    op = w.one("SELECT core_operator()::text") or w.person(9, json.dumps({"kind": "Person", "name": "operator"}))
    w.su.execute("INSERT INTO core_operator_id (id) SELECT %s WHERE NOT EXISTS (SELECT 1 FROM core_operator_id)", (op,))
    w.run(op, "SELECT core_node_key('type:Note', %s)", (json.dumps({"kind": "Type", "name": "Note", "list_orders": ["pages"]}),))
    w.su.execute("DELETE FROM node_head WHERE seq % 3 = 0")

def held(w): return {t: rows(w, t) for t in ("node", "link", "fact")}

def rights(w, people):
    """who sees and who may change each record, asked the way every read and write asks"""
    out = {}
    for p in people + [ALL]:
        for f in ("core_may_see", "core_may_change"):
            out[p, f] = sorted(r[0] for r in w.run(p, "SELECT id::text FROM node WHERE %s(id)" % f))
    return out

new = World(NEW)                       # first: it makes the four logins
moved = brain_at_118()
people = company(moved)
older(moved)
had, could = held(moved), rights(moved, people)
for n, sha in [s for s in ledger() if s[0] > FIRST]:
    with open(os.path.join(REPO, "core", "sql", "steps", "%d.sql" % n)) as f:
        psql("BEGIN; SET LOCAL lock_timeout = '5s';\n" + f.read() + "\n;RESET ROLE; COMMIT;", db=MOVED)
moved.su.execute("INSERT INTO core_setting (key, value) VALUES ('fills_on', 'true')")   # as the new brain of the tests has it

# right after the steps, before any fill has run: no list takes the order index for complete, and a list answers as the records say
by_pages = lambda p: [r[0] for r in moved.run(p, """SELECT id::text FROM core_find_sorted('Note', NULL, NULL, NULL, NULL, NULL, false, 'pages',
    NULL, NULL, NULL, NULL, true, 5000, 5000)""")]
truth = lambda p: [r[0] for r in moved.run_owner(p, """SELECT id::text FROM node WHERE b2_json(body) ->> 'kind' = 'Note' AND core_may_see(id)
    AND NOT EXISTS (SELECT 1 FROM node_end e WHERE e.node = id) ORDER BY (b2_json(body) ->> 'pages')::numeric, seq""")]
C.add("4 right after the steps the lists read no index as complete and answer as the records say",
      not moved.one("SELECT core_sort_key_begun()") and not moved.one("SELECT complete FROM core_prepared() WHERE name = 'sort_key'")
      and all(by_pages(p) == truth(p) for p in people[:3]), [len(by_pages(p)) for p in people[:3]])
bare = moved.one("SELECT count(*) FROM node n WHERE NOT EXISTS (SELECT 1 FROM node_head h WHERE h.node = n.id)")
C.add("4 a read by kind finds the records that have no head yet", bare > 0 and not moved.rows('''SELECT id, b2_json(body) ->> 'kind', octet_length(body), at, seq FROM node
    EXCEPT SELECT node, kind, bytes, at, seq FROM record_head''') and moved.one("SELECT count(*) FROM record_head") == moved.one("SELECT count(*) FROM node"), "%d without" % bare)
off = {n: moved.run_owner(people[0], "SELECT prepared_difference(%s)", (n,))[0][0] for (n,) in moved.rows("SELECT name FROM core_prepared()")}
C.add("4 every table made from the truth is what the truth says", not any(off.values()), off)
heads = lambda: rows(moved, "node_head"); had_heads = heads(); drain = lambda: moved.run(None, "SELECT * FROM core_search_drain(200, 10000)")
state = lambda: moved.rows("SELECT running, filled, made, \"left\" FROM core_head_fill_state()")[0]
drain()
C.add("4 the fill of the heads does not start by itself", heads() == had_heads and state() == (False, False, 0, bare) and moved.one("SELECT count(*) FROM head_fill_made") == 0, state())
C.add("4 no session starts, ends or undoes it", all(moved.act(p, "SELECT core_head_fill_%s()" % f).startswith("refused") for p in people[:2] + [None] for f in ("start", "stop", "undo")))
moved.su.execute("SELECT core_head_fill_start()")
moved.run_owner(None, "SELECT core_head_fill_more(0)")
C.add("4 switched on, it names each head it writes", len(heads()) - len(had_heads) == bare and moved.one("SELECT count(*) FROM head_fill_made") == bare, state())
moved.run_owner(None, "SELECT core_head_fill_more(0)")
C.add("4 a call that comes with no time left still brings it to its end", state() == (True, True, bare, 0), state())
moved.su.execute("SELECT core_head_fill_undo()")
C.add("4 its way back takes what it wrote and nothing else", heads() == had_heads and state() == (False, False, 0, bare)
      and moved.one("SELECT count(*) FROM sort_kind") == 0 and moved.one("SELECT count(DISTINCT (node, field)) FROM sort_key WHERE field <> ''") == 0, state())
big = [r[0] for r in moved.rows("SELECT n.id FROM node n WHERE NOT EXISTS (SELECT 1 FROM node_head h WHERE h.node = n.id) ORDER BY n.id LIMIT 6")]
bodies = {i: moved.one("SELECT body FROM node WHERE id = %s", (i,)) for i in big}
moved.su.execute("ALTER TABLE node DISABLE TRIGGER USER")
moved.su.execute("UPDATE node SET body = left(body, -1) || ', \"fill\": \"' || (SELECT string_agg(md5(g::text), '') FROM generate_series(1, 60000) g) || '\"}' WHERE id = ANY (%s)", (big,))
moved.su.execute("SELECT core_head_fill_start()"); moved.run_owner(None, "SELECT core_head_fill_more(0)")
C.add("4 large bodies cut a batch short", 0 < state()[2] < 6, state())
for i, b in bodies.items(): moved.su.execute("UPDATE node SET body = %s WHERE id = %s", (b, i))
moved.su.execute("ALTER TABLE node ENABLE TRIGGER USER"); moved.su.execute("SELECT core_head_fill_undo()")
moved.su.execute("SELECT core_head_fill_start()"); drain()
C.add("4 filled, it says so", state() == (True, True, bare, 0), state())
moved.su.execute("SELECT core_head_fill_stop()")
C.add("4 what was not filled is filled", moved.one("SELECT core_heads_filled()") and moved.one("SELECT bool_and(complete) FROM core_prepared()") and moved.one("SELECT count(DISTINCT (node, field)) FROM sort_key WHERE field <> ''") == 40, moved.one("SELECT count(DISTINCT (node, field)) FROM sort_key WHERE field <> ''"))

with open(os.path.join(REPO, "core", "sql", "steps", "leftovers")) as f: left = [l.strip().split(None, 2) for l in f if l.strip() and l[0] != "#"]
kept = [name for _, what, name in left if what in ("table", "view")]
C.add("1 what a step left behind is there", all(moved.one("SELECT to_regclass(%s) IS NOT NULL", (t,)) for t in kept), kept)
fires = moved.rows("""SELECT c.relname || '.' || t.tgname, pg_get_triggerdef(t.oid) LIKE '%% WHEN (false) %%' FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid
    WHERE c.relname || '.' || t.tgname = ANY (%s)""", ([name for _, what, name in left if what == "trigger"],))
C.add("1 a trigger a step left behind never fires", len(fires) == sum(what == "trigger" for _, what, _ in left) and all(f for _, f in fires), [t for t, f in fires if not f])
for _, what, t in reversed(left):   # a later one may read an earlier one
    if what in ("table", "view"): moved.su.execute("DROP %s %s" % (what.upper(), t))
for what in ("trigger", "function"):
    for name in [n for _, k, n in left if k == what]:
        moved.su.execute("DROP FUNCTION %s" % name if what == "function" else "DROP TRIGGER %s ON %s" % tuple(name.split(".")[::-1]))
for _ in range(3): moved.su.execute("SELECT core_consent_fill_more(1000)")   # a fill ended leaves the setting a new brain has
while moved.one("SELECT NOT core_used_filled()"): moved.su.execute("SELECT core_used_fill_more(1000)")   # so does the fill of last use
moved.su.execute("DELETE FROM core_setting WHERE key IN ('life_count_fill', 'life_count_folded')")   # the count fill's place: a new brain writes it at its first drain
moved.su.execute("DELETE FROM core_setting WHERE key = ANY (%s)", ([name for _, what, name in left if what == "setting"],))
C.add("4 rights in force start empty, and nothing reads them", moved.one("SELECT count(*) FROM right_end") == 0 and not moved.one("SELECT core_rights_filled()"))
while moved.run_owner(None, "SELECT core_rights_fill_more(50)")[0][0] or not moved.one("SELECT core_rights_filled()"): pass
C.add("4 filled, rights in force are what the facts say", moved.one("SELECT core_rights_now_check()") == 0 and moved.one("SELECT count(*) FROM right_end") > 0)
C.add("5 the log of ties starts empty, and nothing reads it", not moved.one("SELECT core_link_log_filled()") and not moved.one("SELECT core_link_log_reads()"))
while moved.run_owner(None, "SELECT core_link_log_fill_more(50)")[0][0] or not moved.one("SELECT core_link_log_filled()"): pass
C.add("5 filled, the log of ties is what the halves say", moved.one("SELECT core_link_log_check()") == 0 and moved.one("SELECT count(*) FROM link_log") > 0)
apart = differences(digest(MOVED), digest(NEW))
C.add("1 a moved brain has the tables, functions, rights and rules of a new one", not apart, apart[:8])
for t in BORN_WITH: C.add("2 %s holds the rows of a new brain" % t, rows(moved, t) == rows(new, t))
has = held(moved)
for t in had: C.add("3 every %s is unchanged" % t, had[t] == has[t], "%d rows" % len(has[t]))
C.add("3 nobody sees or may change more or less than before", could == rights(moved, people), "%d answers" % sum(len(v) for v in could.values()))
late = moved.node(people[1], 300, json.dumps({"kind": "Note", "name": "after", "pages": 7}))
moved.must(people[1], "UPDATE node SET body = %s, rev = 2 WHERE id = %s", (json.dumps({"kind": "Note", "name": "after", "pages": 8}), late))
C.add("5 it is written to as before", moved.one("SELECT DISTINCT x FROM sort_key WHERE node = %s AND field <> ''", (late,)) == 8
      and [r[0] for r in moved.run(people[1], "SELECT id::text FROM core_find('Note', 'after', NULL, NULL, NULL, NULL, false, NULL, false, 9, 99)") if r[0]] == [late])
finish("steps", C, "a brain that moved step by step is the same as a new one")
