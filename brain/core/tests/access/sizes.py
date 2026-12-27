"""What the database holds, as names and numbers only (core_report.size_rows): bytes of each table and index, bytes and rows of each
class, records by kind (live and ended apart), runs a day, facts by the class of their writer, search entries by kind, and rows waiting
for vacuum. No name carries an id or a word a person wrote: a kind is named only when the core writes it or a package puts it in force
for everyone; a kind a person put in force on herself or her group counts as 'other', as does any other text. The login core_verify
calls the size rows on their own and the health report as before, and nothing else. A part that cannot run says why, and the rest
still comes."""
import json, os, re, time
import psycopg
from lc import *

C = Checks(); numbers = {}
w, op = world("core_sizes")
P = person(w, 2, "Jane Example")
SECRET = "JaneExampleLeavesAcmeInMay"
notes = [new(w, P, {"kind": "Memo", "title": "memo %d" % i}) for i in range(2)]
new(w, P, {"kind": "Jane Example private", "title": "a word of hers"})              # a kind declared nowhere, with a person's words
new(w, P, {"kind": P, "title": "kind is an id"})                                     # a kind that is an id
w.run(P, "SELECT core_end(%s, 'person')", (notes[0],))                               # its maker ends it

def land(who, scope, kname):
    """who puts in force on scope a setup that declares kname (a Kind/1), as an ordinary write through core_app"""
    s = new(w, who, {"kind": "Setup", "name": "s " + kname, "version": 1, "shape": "Setup/1"})
    k = new(w, who, {"kind": "Kind", "name": kname, "shape": "Kind/1", "fields": ["title"]})
    w.link(who, k, s, IN); w.link(who, scope, s, 110)
G = new(w, P, {"kind": "Group", "name": "her group"})
land(P, P, SECRET)                                                                    # on her own person record
land(P, G, SECRET + "Group")                                                          # on a group she made
land(op, ALL, "Ticketing")                                                            # a package's kind in force for everyone
w.run(P, "SELECT core_node_new(%s)", (J({"kind": SECRET, "title": "x"}),))
w.run(P, "SELECT core_node_new(%s)", (J({"kind": SECRET + "Group", "title": "y"}),))
w.run(op, "SELECT core_node_new(%s)", (J({"kind": "Ticketing", "title": "z"}),))
landed = dict(w.rows("SELECT kname, scope::text FROM landed_kind WHERE kname IN (%s, %s, 'Ticketing')", (SECRET, SECRET + "Group")))
C.add("setup: the three kinds are in force where they were put", landed.get(SECRET) == P and landed.get(SECRET + "Group") == G
      and landed.get("Ticketing") == ALL, landed)
w.su.execute("INSERT INTO run (id, automation, by) VALUES (gen_random_uuid(), %s, %s)", (op, op))   # one run, in the runs' own table

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
began = time.monotonic(); rows = dict(w.rows("SELECT name, faults FROM core_report.size_rows()")); numbers["seconds"] = round(time.monotonic() - began, 3)
numbers["rows"] = len(rows)
C.add("every name ends in _count", len(rows) > 20 and all(n.endswith("_count") for n in rows), [n for n in rows if not n.endswith("_count")])
C.add("no name holds an id", not [n for n in rows if UUID.search(n)], [n for n in rows if UUID.search(n)])
C.add("no name holds a word of a record or of a person, nor a kind she put in force on herself or her group",
      not [n for n in rows if re.search("jane|example|private|word|leaves|acme", n, re.I)], [n for n in rows if re.search("jane|acme", n, re.I)])
C.add("no part is left unseen", not [n for n in rows if "_not_seen_" in n], [n for n in rows if "_not_seen_" in n])
C.add("bytes: the database, a table and an index", rows.get("core_bytes_database_count", 0) > 0 and rows.get("core_bytes_table_node_count", 0) > 0
      and rows.get("core_bytes_index_node_pkey_count", 0) > 0)
C.add("class: bytes and rows of each class, and no table without a class",
      all(rows.get("core_class_%s_bytes_count" % c, 0) > 0 for c in ("truth", "now", "made")) and "core_class_none_bytes_count" not in rows
      and rows.get("core_class_truth_rows_estimated_count") is not None, {k: v for k, v in rows.items() if k.startswith("core_class_")})
C.add("records by a kind the core writes, live and ended apart", rows.get("core_records_Person_live_count", 0) >= 2, rows.get("core_records_Person_live_count"))
C.add("a kind in force for everyone is named", rows.get("core_records_Ticketing_live_count") == 1, rows.get("core_records_Ticketing_live_count"))
C.add("a kind declared nowhere, an id, and kinds she put in force on herself and her group count as other, ended apart",
      rows.get("core_records_other_live_count", 0) >= 5 and rows.get("core_records_other_ended_count") == 1,
      (rows.get("core_records_other_live_count"), rows.get("core_records_other_ended_count")))
C.add("runs a day, counted in the runs' own table: seven days, today's run", all("core_runs_day_%d_count" % i in rows for i in range(7))
      and rows["core_runs_day_0_count"] == 1, {k: v for k, v in rows.items() if k.startswith("core_runs_")})
C.add("facts by writer: a class, sampled and so named", rows.get("core_facts_by_core_sampled_count", 0) > 0
      and all(re.fullmatch(r"core_facts_by_[a-z]+_sampled_count", n) for n in rows if n.startswith("core_facts_")))
C.add("search entries by kind, sampled and so named", any(n.startswith("core_search_") for n in rows)
      and all(n.endswith("_sampled_count") for n in rows if n.startswith("core_search_")))
C.add("rows waiting for vacuum, the statistics' estimate and so named", "core_dead_node_estimated_count" in rows)

vr = dict(w.rows("SELECT name, faults FROM core_report.verify_report()"))
C.add("the health report no longer gives the size rows", not [n for n in vr if n.startswith(("core_bytes_", "core_records_", "core_runs_day_"))])
C.add("shared/deploy/run/sizes asks for the size rows under a statement time limit, as core_verify",
      all(x in open(os.path.join(REPO, "shared", "deploy", "run", "sizes")).read() for x in ("statement_timeout", "core_report.size_rows()", "VERIFY_DSN")))

# ---------- the verify login: its two calls, nothing else
def as_verify(sql):
    try:
        with w.su.transaction():
            w.su.execute("SET LOCAL ROLE core_verify"); return ("rows", w.su.execute(sql).fetchall())
    except psycopg.Error as e: return ("refused", str(e).split("\n")[0])
r = as_verify("SELECT name, faults FROM core_report.size_rows()")
C.add("core_verify calls the size rows on their own", r[0] == "rows" and {n for n, _ in r[1]} == set(rows), r[0])
r = as_verify("SELECT name, faults FROM core_report.verify_report()")
C.add("core_verify still runs the health report", r[0] == "rows" and any(n == "core_closure_check" for n, _ in r[1]), r[0])
for f in ("core_report.kind_name('Work')", "core_report.writer_class('core')", "core_report.rows_about('public.node')"):
    r = as_verify("SELECT * FROM " + f)
    C.add("core_verify cannot call %s" % f, r[0] == "refused", r)
for t in ("fact", "node_now", "run"):
    r = as_verify("SELECT count(*) FROM " + t)
    C.add("core_verify cannot read a table (%s)" % t, r[0] == "refused", r)

# ---------- a part whose lock is held says so; one cut by the caller's time limit says so, with every part after it
lock = psycopg.connect(dbname=w.su.info.dbname)
lock.execute("LOCK TABLE public.search_idx IN ACCESS EXCLUSIVE MODE")                 # held until rollback
began = time.monotonic(); held = dict(w.rows("SELECT name, faults FROM core_report.size_rows()")); numbers["held_seconds"] = round(time.monotonic() - began, 3)
lock.rollback(); lock.close()
C.add("the parts that measure or read the held table say lock: bytes, class, search",
      all(held.get("core_%s_not_seen_lock_count" % p) == 1 for p in ("bytes", "class", "search")), {k: v for k, v in held.items() if "_not_seen_" in k})
C.add("the other parts still come", "core_records_Person_live_count" in held and "core_runs_day_0_count" in held
      and "core_facts_by_core_sampled_count" in held and "core_dead_node_estimated_count" in held)
C.add("a held lock is waited for briefly", numbers["held_seconds"] < 3, numbers["held_seconds"])
with w.su.transaction():
    w.su.execute("SET LOCAL statement_timeout = '1ms'")
    cut = dict(w.su.execute("SELECT name, faults FROM core_report.size_rows()").fetchall())
C.add("a part cut by the caller's time limit says time, every part after it too, and the rows came",
      any(k.endswith("_not_seen_time_count") for k in cut) and "core_dead_not_seen_time_count" in cut, sorted(cut))

finish("sizes", C, "the size rows are names and numbers, a call of their own for core_verify, and say why a part is not seen", numbers,
       "one fresh database; records and kinds written as a person and as the operator through core_app, the rows read as the owner and as core_verify")
