"""A prepared table is never the truth and never decides who sees (decisions 3 and 13).
  1 after writes, grants and filings, each table's check counts 0 rows that differ: search_doc, sort_key, sort_kind, cgrant
  2 a row planted in search_doc for a stranger gives the stranger nothing; the check counts it
  3 each rebuild brings its check back to 0, and the finds answer as before"""
from lib import *

w = World("reading_prepared_tables"); C = Checks()
WRITER, READER, STRANGER = (w.person(800 + i, J({"kind": "Person", "name": n})) for i, n in enumerate(("writer", "reader", "stranger")))
w.run(WRITER, "SELECT core_node_key('type:Note', %s)", (J({"kind": "Type", "name": "Note", "list_orders": ["n"]}),))
box = new(w, WRITER, {"kind": "Collection", "name": "box"}); w.link(WRITER, READER, box, SEE)
notes = [new(w, WRITER, {"kind": "Note", "n": i, "text": "lime %d" % i}) for i in range(50)]
for n in notes[::5]: w.link(WRITER, n, box, IN)
for n in notes[::7]: w.link(WRITER, READER, n, SEE)
for n in notes[1::6]: w.must(WRITER, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Note", "n": 99, "text": "lemon"}), n))
w.unlink(WRITER, READER, notes[7], SEE)

TABLES = ("search_doc", "sort_key", "sort_kind", "cgrant")
check = lambda t: w.one("SELECT core_%s_check()" % t)
for t in TABLES: C.add("1 %s equals what the truth makes it" % t, check(t) == 0, check(t))

before = {who: sorted(find(w, who, "Note", "lime")) for who in (WRITER, READER)}
w.su.execute("UPDATE search_doc SET keys = keys || %s::uuid WHERE node = %s", (STRANGER, notes[3]))
C.add("2 a planted row gives the stranger nothing", find(w, STRANGER, "Note", "lime") == [])
C.add("2 the check counts the planted row", check("search_doc") >= 1)

for t in TABLES:
    w.run_owner(WRITER, "SELECT core_%s_rebuild()" % t)
    C.add("3 after its rebuild %s differs in 0 rows" % t, check(t) == 0)
C.add("3 the finds answer as before", all(sorted(find(w, who, "Note", "lime")) == before[who] for who in before))

finish("reading_prepared_tables", C, "prepared tables equal the truth and never decide sight")
