"""The search table's writers make nobody wait who does not change the same record.
- Two open transactions each make 2,000 records holding the same new words, in opposite order; a third files records of its own into
  a collection that another person also holds. Each runs while the others are still open, with lock_timeout 3 s: none of them waits.
- 12 writers add and take away see links on ONE record, 20 rounds each: its row ends as core_search_doc_rebuilt says.
- A record that goes leaves no row, and nothing of its words: words are numbers made from the words, kept in no table of their own."""
import json, threading
from lib import *

DB = "core_search_writers"; w = World(DB); su = w.su; C = Checks(); numbers = {}
OP = bootstrap(DB, "operator@search-writers.example")
A, B, D = w.person(2, "anna"), w.person(3, "boris"), w.person(4, "dora")
BOX = w.run(A, "SELECT core_node_new('{\"kind\":\"Folder\"}')::text")[0][0]
w.link(A, B, BOX, SEE)
mine = [r[0] for r in w.run(A, "SELECT core_node_new(b)::text FROM unnest(%s::text[]) b",
                            ([json.dumps({"kind": "Note", "text": "old %d" % i}) for i in range(300)],))]
words = ["zz%03dnew" % i for i in range(40)]
def bodies(order, tag): return [json.dumps({"kind": "Note", "text": "%s %d " % (tag, i) + " ".join(order)}) for i in range(2000)]

def open_tx(caller):
    c = app_conn(DB); c.autocommit = True; c.execute("BEGIN"); c.execute("SELECT set_config('core.caller', %s, true)", (caller,))
    c.execute("SET LOCAL lock_timeout = '3s'"); c.execute("SET LOCAL idle_in_transaction_session_timeout = '120s'"); return c
def step(name, c, sql, p):
    try: c.execute(sql, p); return "done"
    except Exception as e: return "waited: " + str(e).split("\n")[0][:90]

c1, c2, c3 = open_tx(A), open_tx(B), open_tx(A)
r1 = step("first", c1, "SELECT count(core_node_new(b)) FROM unnest(%s::text[]) b", (bodies(words, "one"),))
r2 = step("second", c2, "SELECT count(core_node_new(b)) FROM unnest(%s::text[]) b", (bodies(words[::-1], "two"),))
r3 = step("filing", c3, "INSERT INTO link (src, dst, kind) SELECT x, %s, 5 FROM unnest(%s::uuid[]) x", (BOX, mine[:200]))
for c in (c1, c2, c3):
    try: c.execute("COMMIT")
    except Exception: pass
    c.close()
numbers.update(first=r1, second=r2, filing=r3)
C.add("two open writers bringing the same 40 new words in opposite order: neither waits (%s / %s)" % (r1, r2), r1 == r2 == "done")
C.add("filing 200 records into a shared collection beside them does not wait (%s)" % r3, r3 == "done")

ONE = mine[250]; errs = []
holders = [w.person(500 + i, "p%d" % i) for i in range(12)]
def churn(i):
    p = holders[i]; c = app_conn(DB)
    for _ in range(20):
        for sql in ("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2"):
            try:
                with As(c, A) as x: x.execute(sql, (p, ONE))
            except Exception as e: errs.append(str(e).split("\n")[0][:90])
    c.close()
th = [threading.Thread(target=churn, args=(i,)) for i in range(12)]; [t.start() for t in th]; [t.join() for t in th]
same = w.one("""SELECT count(*) FROM core_search_doc_rebuilt() r FULL JOIN (SELECT * FROM search_doc WHERE cardinality(keys) > 0) d ON d.node = r.node
                WHERE coalesce(r.node, d.node) = %s AND (d.keys, d.words, d.seq) IS DISTINCT FROM (r.keys, r.words, r.seq)""", (ONE,)) == 0
C.add("12 writers adding and taking away links of one record, 20 rounds: its row is its rebuild (%d errors)" % len(errs), same and not errs, sorted(set(errs))[:3])
C.add("the whole table equals its rebuild", w.one("SELECT core_search_doc_check()") == 0)

x = w.run(A, "SELECT core_node_new(%s)::text", (json.dumps({"kind": "Note", "text": "zzgoneword"}),))[0][0]
with su.transaction():   # SETUP ONLY: its ties go with the triggers off; the record itself goes as an erase takes it
    su.execute("SET LOCAL session_replication_role = replica")
    su.execute("DELETE FROM link WHERE dst = %s OR src = %s", (x, x)); su.execute("DELETE FROM closure WHERE node = %s", (x,))
    su.execute("DELETE FROM core_creator WHERE node = %s", (x,)); su.execute("DELETE FROM fact WHERE node = %s", (x,))
    su.execute("SET LOCAL session_replication_role = DEFAULT"); su.execute("DELETE FROM node WHERE id = %s", (x,))
word_table = w.one("SELECT to_regclass('search_word') IS NOT NULL")
C.add("a record that goes leaves no row, and no table keeps its words", w.one("SELECT count(*) FROM search_doc WHERE node = %s", (x,)) == 0
      and (not word_table or w.one("SELECT count(*) FROM search_word WHERE w = 'zzgoneword'") == 0))
finish("search_writers", C, "open writers: %s / %s / %s" % (r1, r2, r3), numbers, "invented records on bbb")
