"""The stream of changes, by position (decision 4) and with its term (decision 11).
  1 a window gives at most lim facts, in position order
  2 read on from where the last window stood, every fact comes once: nothing skipped, nothing twice
  3 a reader is given only facts it may read: the core's own facts of a record need change on it, so sight alone gives none
  4 the stream's term is two days by default"""
from lib import *

w = World("reading_stream_window"); C = Checks()
WRITER, READER = w.person(700, J({"kind": "Person", "name": "writer"})), w.person(701, J({"kind": "Person", "name": "reader"}))
notes = [new(w, WRITER, {"kind": "Note", "n": i}) for i in range(60)]
for n in notes[:5]: w.link(WRITER, READER, n, CHANGE)
for n in notes[5:10]: w.link(WRITER, READER, n, SEE)
w.run(WRITER, "SELECT core_change_seq(100000)")                         # the sequencer gives each fact its position
everything = w.one("SELECT count(*) FROM fact WHERE node = ANY (%s::uuid[])", (notes,))

READ = "SELECT pos, id, node::text, upto FROM core_change_read(%s, NULL, NULL, %s)"
def stream(who, lim):
    """-> (facts as (pos, id, node), the largest window seen)"""
    got, after, widest = [], 0, 0
    for _ in range(10000):
        rows = w.run(who, READ, (after, lim))
        facts = [r for r in rows if r[1] is not None]; widest = max(widest, len(facts))
        got += [(r[0], r[1], r[2]) for r in facts]
        last = rows[-1] if rows else None
        if last is None or last[3] is None or last[3] == after: return got, widest
        after = last[3]
    raise RuntimeError("the stream did not end")

for lim in (1, 7, 50):
    got, widest = stream(WRITER, lim)
    mine = [g for g in got if g[2] in notes]
    C.add("1 lim %d: no window holds more than lim facts" % lim, widest <= lim, widest)
    C.add("1 lim %d: in position order" % lim, [g[0] for g in got] == sorted(g[0] for g in got))
    C.add("2 lim %d: every fact of the writer's notes once" % lim, len(mine) == everything and len({g[1] for g in mine}) == len(mine), "%d of %d" % (len(mine), everything))

seen = {g[2] for g in stream(READER, 20)[0]}
C.add("3 the reader is given the facts of the notes it may change", set(notes[:5]) <= seen)
C.add("3 and of no note it only sees or does not see", not (set(notes[5:]) & seen))
C.add("4 the stream's term is two days by default", w.one("SELECT core_keep_days('change_keep_days')") == 2)

finish("reading_stream_window", C, "the stream gives each fact once, by position, within lim")
