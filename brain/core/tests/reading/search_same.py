"""The search table (search_doc) gives the same records in the same order as the old index (search_idx), and its fill and its
writers agree. A brain of SIZE records (default 10,000) is made as rows were before the table: then the old index is made, and the
fill makes the new rows in batches while another session edits bodies and makes and takes away see links. Then:
- core_search_doc_check() is 0;
- 4,000 finds as core_find asks them (the caller's keys merged, one word or two, newest first or oldest first, with or without a
  cursor) give the same ids in the same order from both;
- a record that goes takes its row with it.
With FILL_ONLY=1 the old index, the check and the finds are left out: the run times the fill alone (SIZE=100000)."""
import os, random, threading, time
from lib import *

SIZE = int(os.environ.get("SIZE", "10000")); FILL_ONLY = os.environ.get("FILL_ONLY") == "1"
DB = "core_search_same"; w = World(DB); su = w.su; C = Checks(); numbers = {"records": SIZE}; random.seed(7)
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
people = [w.person(100 + i, "person %d" % i) for i in range(200)]
boxes = [w.node(people[i], 50 + i, "box %d" % i) for i in range(20)]

# SETUP ONLY: the records are written with the triggers off, as a brain whose rows were made before the table
t = time.time()
su.execute("SET session_replication_role = replica"); su.execute("SELECT set_config('core.caller', %s, false)", (ALL,))
su.execute("""CREATE TEMP TABLE r AS SELECT core_new_id() AS id, (%s::uuid[])[1 + (g %% 200)] AS by, g,
                json_build_object('kind', CASE WHEN g %% 3 = 0 THEN 'Note' ELSE 'Task' END, 'text',
                  (SELECT string_agg('word' || floor(exp(random() * ln(5000)))::int, ' ') FROM generate_series(1, 120) WHERE g > 0))::text AS body
              FROM generate_series(1, %s) g""", (people, SIZE))
su.execute("INSERT INTO node (id, body, by) SELECT id, body, by FROM r ORDER BY g")
su.execute("INSERT INTO link (src, dst, kind) SELECT by, id, 3 FROM r")
su.execute("""INSERT INTO link (src, dst, kind) SELECT DISTINCT p, r.id, 2 FROM r, LATERAL (SELECT (%s::uuid[])[1 + ((r.g * 7 + i) %% 200)] p
              FROM generate_series(1, CASE WHEN r.g %% 20 = 0 THEN 20 WHEN r.g %% 7 = 0 THEN 5 ELSE 0 END) i) x WHERE p <> r.by""", (people,))
su.execute("INSERT INTO link (src, dst, kind) SELECT id, (%s::uuid[])[1 + (g %% 20)], 5 FROM r WHERE g %% 4 = 0", (boxes,))
su.execute("INSERT INTO closure (node, kind, anc, paths) SELECT id, 5, (%s::uuid[])[1 + (g %% 20)], 1 FROM r WHERE g %% 4 = 0", (boxes,))
su.execute("SET session_replication_role = DEFAULT")
su.execute("TRUNCATE search_doc, search_doc_fill"); su.execute("ANALYZE")
numbers["setup_s"] = round(time.time() - t, 1); print("setup", numbers["setup_s"], flush=True)
if not FILL_ONLY:
    t = time.time(); su.execute("SELECT core_search_repair()"); numbers["old_index_s"] = round(time.time() - t, 1); print("old index", numbers["old_index_s"], flush=True)
by_of = dict(su.execute("SELECT id, by FROM r").fetchall()); mine = list(by_of)

# ---- the fill, raced by a writer
stop, errors, writes = threading.Event(), [], [0]
def writer():
    c = connect(DB); rnd = random.Random(3)
    while not stop.is_set():
        n = rnd.choice(mine); p = rnd.choice(people); op = rnd.randrange(3)
        try:
            with As(c, by_of[n]) as x:
                if op == 0: x.execute("UPDATE node SET body = body || ' wordraced', rev = rev + 1 WHERE id = %s", (n,))
                elif op == 1: x.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2) ON CONFLICT DO NOTHING", (p, n))
                else: x.execute("DELETE FROM link WHERE dst = %s AND kind = 2 AND src = %s", (n, p))
            writes[0] += 1
        except Exception as e: errors.append(str(e).split("\n")[0][:120])
    c.close()
th = threading.Thread(target=writer, daemon=True); th.start()
t, calls, held = time.time(), 0, 0
while True:
    r = w.one("SELECT core_search_doc_fill(500)"); calls += 1
    if r is None: break
    held += r == 0
numbers["fill_s"] = round(time.time() - t, 1); numbers["fill_calls"] = calls; numbers["fill_calls_held"] = held
stop.set(); th.join()
numbers["raced_writes"] = writes[0]; numbers["writer_errors"] = len(set(errors))
C.add("the fill of %d records ends, in calls of 500 records each" % SIZE, calls >= SIZE // 500, numbers["fill_s"])
C.add("a writer raced the fill (%d writes)" % writes[0], writes[0] > 20 and not errors, sorted(set(errors))[:3])
if not FILL_ONLY: t = time.time(); C.add("the table equals its rebuild after the race", w.one("SELECT core_search_doc_check()") == 0); numbers["check_s"] = round(time.time() - t, 1); print("check", numbers["check_s"], flush=True)

if not FILL_ONLY:
    # ---- the same finds from both
    words = [r[0] for r in su.execute("""SELECT t FROM (SELECT t, count(*) c FROM node, unnest(core_terms(body)) t WHERE t LIKE 'word%%' GROUP BY t) x
                                         ORDER BY c DESC""").fetchall()]
    picks = [words[0], words[10], words[len(words) // 2], words[-1], "#kind:Note", "wordraced"]
    def old(ks, ts, up, below):
        return [r[0] for r in su.execute("""
          SELECT node FROM (SELECT DISTINCT ON (s.seq) s.seq, s.node FROM search_idx s
             WHERE s.key = ANY (%s::uuid[]) AND s.term = %s AND s.seq IS NOT NULL AND (%s::bigint IS NULL OR CASE WHEN %s THEN s.seq > %s ELSE s.seq < %s END)
               AND NOT EXISTS (SELECT 1 FROM unnest(%s::text[]) m(t) WHERE NOT EXISTS (SELECT 1 FROM search_idx s2 WHERE s2.key = s.key AND s2.term = m.t AND s2.seq = s.seq))) y
          ORDER BY CASE WHEN %s THEN seq END, seq DESC LIMIT 20""", (ks, ts[0], below, up, below, below, ts[1:], up)).fetchall()]
    def new(ks, ts, up, below):
        return [r[0] for r in su.execute("""
          SELECT node FROM search_doc WHERE keys && %s::uuid[] AND words @> %s::bigint[]
             AND (%s::bigint IS NULL OR CASE WHEN %s THEN seq > %s ELSE seq < %s END)
          ORDER BY CASE WHEN %s THEN seq END, seq DESC LIMIT 20""", (ks, ids[tuple(ts)], below, up, below, below, up)).fetchall()]
    ids = {}
    for a_ in picks:
        for b_ in [None] + picks[:3]:
            ts_ = (a_,) if b_ is None else (a_, b_)
            ids[ts_] = w.one("SELECT core_search_words(%s::text[])", (list(ts_),))
    keys = {p: w.one("SELECT core_find_keys(%s, false)", (p,)) for p in people}; keys.update({b: [b] for b in boxes})
    rnd, finds, differ = random.Random(11), 0, []
    seqs = [r[0] for r in su.execute("SELECT seq FROM node ORDER BY seq").fetchall()]
    while finds < 4000:
        p = rnd.choice(people + boxes); ks = keys[p]
        ts = [rnd.choice(picks)] + ([rnd.choice(picks[:3])] if rnd.random() < 0.3 else [])
        up = rnd.random() < 0.3; below = rnd.choice(seqs) if rnd.random() < 0.3 else None
        a, b = old(ks, ts, up, below), new(ks, ts, up, below); finds += 1
        if a != b: differ.append((str(p), ts, up, below, len(a), len(b)))
    numbers["finds"] = finds; numbers["finds_differ"] = len(differ)
    C.add("4,000 finds give the same ids in the same order from both", not differ, differ[:3])

# ---- a record that goes takes its row
x = mine[0]
with su.transaction():   # SETUP ONLY: its ties go with the triggers off; the record itself goes as an erase takes it
    su.execute("SET LOCAL session_replication_role = replica")
    su.execute("DELETE FROM link WHERE dst = %s OR src = %s", (x, x)); su.execute("DELETE FROM closure WHERE node = %s", (x,))
    su.execute("DELETE FROM core_creator WHERE node = %s", (x,)); su.execute("DELETE FROM fact WHERE node = %s", (x,))
    su.execute("SET LOCAL session_replication_role = DEFAULT"); su.execute("DELETE FROM node WHERE id = %s", (x,))
C.add("a record that goes leaves no row", w.one("SELECT count(*) FROM search_doc WHERE node = %s", (x,)) == 0)
numbers["sizes"] = dict(search_doc=w.one("SELECT pg_total_relation_size('search_doc')"),
                        search_idx=w.one("SELECT pg_total_relation_size('search_idx')"), bodies=w.one("SELECT sum(octet_length(body)) FROM node"))
finish("search_same" + ("_fill" if FILL_ONLY else ""), C, "%d records filled in %.1f s while %d writes raced; %s" %
       (SIZE, numbers["fill_s"], writes[0], "fill only" if FILL_ONLY else "%d finds, %d differ" % (numbers["finds"], numbers["finds_differ"])),
       numbers, "records of about 1.2 KB, 1 to 20 holders, a quarter in collections")
