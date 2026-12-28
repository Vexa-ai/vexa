"""Read page by page, a find gives every record of its set exactly once, and the sorted find the same records in the field's order (decision 2).
  1 newest first and oldest first, at page sizes 1, 7 and 50: each record of the set once, none of another, in seq order
  2 a find by a field the kind's Type lists (sort_key) gives the same records as the plain find that judges each record
  3 the sorted find by that field gives the same records, ordered by the field, each once, at page sizes 3 and 40
300 invented notes, a third of them shown to the reader, with a number field `n` and a date field `due`."""
from lib import *

w = World("reading_pages_whole"); C = Checks()
WRITER, READER = w.person(200, J({"kind": "Person", "name": "writer"})), w.person(201, J({"kind": "Person", "name": "reader"}))
w.run(WRITER, "SELECT core_node_key('type:Note', %s)", (J({"kind": "Type", "name": "Note", "list_orders": ["due", "n"]}),))
notes = [new(w, WRITER, {"kind": "Note", "n": i % 9, "due": "2026-%02d-%02dT10:00:00Z" % (1 + i % 12, 1 + i % 28)}) for i in range(300)]
shown = notes[::3]
for n in shown: w.link(WRITER, READER, n, SEE)
C.add("0 the field entries of Note are made", until(lambda: w.one("SELECT core_sort_key_check()") == 0, 10))

for who, truth in ((WRITER, notes), (READER, shown)):
    name = "writer" if who == WRITER else "reader"
    for page in (1, 7, 50):
        down, up = find(w, who, "Note", page=page), find(w, who, "Note", up=True, page=page)
        C.add("1 %s, page %d: newest first gives each record of its set once" % (name, page), sorted(down) == sorted(truth) and len(set(down)) == len(down))
        C.add("1 %s, page %d: oldest first is the same list turned round" % (name, page), up == down[::-1])

cond = {"all": [{"path": "record.n", "op": "eq", "value": 4}]}
plain = {n for i, n in enumerate(notes) if i % 9 == 4}
C.add("2 a find by a listed field gives what judging every record gives (writer)", set(find(w, WRITER, "Note", cond=cond)) == plain)
C.add("2 the same for the reader, who sees a third", set(find(w, READER, "Note", cond=cond)) == plain & set(shown))

SORTED = ("SELECT id::text, h, e, v, seq FROM core_find_sorted('Note', NULL, NULL, NULL, NULL, NULL, false, 'due', %s, %s, %s, %s, false, %s, 2000)")
def sorted_all(who, page):
    out, at = [], (None, None, None, None)
    for _ in range(1000):
        rows = w.run(who, SORTED, at + (page,))
        out += [(r[0], r[3]) for r in rows if r[0] is not None]
        if len(rows) < page: return out
        at = (rows[-1][1], rows[-1][2], rows[-1][3], rows[-1][4])
    raise RuntimeError("sorted find did not end")
due = {n: "2026-%02d-%02dT10:00:00Z" % (1 + i % 12, 1 + i % 28) for i, n in enumerate(notes)}
for page in (3, 40):
    got = sorted_all(READER, page); ids = [g[0] for g in got]
    C.add("3 sorted by due, page %d: the reader's records, each once" % page, sorted(ids) == sorted(shown))
    C.add("3 sorted by due, page %d: latest due first" % page, [due[i] for i in ids] == sorted((due[i] for i in ids), reverse=True))

finish("reading_pages_whole", C, "paged and sorted finds give every record of the set once")
