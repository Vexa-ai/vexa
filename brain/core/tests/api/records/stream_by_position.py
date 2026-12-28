"""The stream of changes: read window by window from a position, a caller gets every fact they may see once, in the order written,
and never more than the window's limit; facts they may not see never come (decision 4). As core_app, a person as the caller."""
import _here, json
from lib import *

READ = "SELECT pos, id, node::text, body FROM core_change_read(%s, %s, NULL, %s)"
TOP = "SELECT hi, more FROM core_change_top(%s, %s)"

w = World("doors_stream"); C = Checks()
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
ann, ben = w.person(2, "Ann"), w.person(3, "Ben")
mine, his = w.node(ann, 100, "Ann's list"), w.node(ben, 101, "Ben's list")
start = w.run(ann, TOP, (0, 1000))[0][0] or 0
for i in range(7):
    w.must(ann if i % 2 == 0 else ben, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'note')",
           (mine if i % 2 == 0 else his, json.dumps({"said": i})))

# the API's leader gives committed facts their positions each tick (stream/leader.py, core_change_seq); here until none waits
for _ in range(20):
    if w.run(None, "SELECT core_change_seq(1000)")[0][0] == 0: break

def all_windows(caller, lim):
    """window by window from start, as the listener reads: -> (facts seen, largest window)"""
    seen, at, widest = [], start, 0
    for _ in range(50):
        hi, more = w.run(caller, TOP, (at, lim))[0]
        rows = w.run(caller, READ, (at, hi, lim))
        facts, tail = [r for r in rows if r[1] is not None], [r for r in rows if r[1] is None]
        widest = max(widest, tail[0][0] if tail else 0)
        seen += facts; at = hi
        if not more: break
    return seen, widest

seen, widest = all_windows(ann, 2)
said = [f[3]["said"] for f in seen if "said" in f[3]]   # the core's own facts of a create come too
C.add("Ann gets each of her own facts once", sorted(said) == [0, 2, 4, 6] and len(set(said)) == len(said), said)
C.add("in the order they were written", said == sorted(said) and [f[0] for f in seen] == sorted(f[0] for f in seen))
C.add("a window holds at most its limit", widest <= 2)
C.add("Ben's facts never come to Ann", all(f[2] not in (his, ben) for f in seen))
again, _ = all_windows(ann, 1000)
C.add("one large window gives exactly what small ones gave", [f[1] for f in again] == [f[1] for f in seen])
C.add("a read from the newest position brings nothing", [r for r in w.run(ann, READ, (w.run(ann, TOP, (0, 1000))[0][0], None, 10))
                                                         if r[1] is not None] == [])

finish("doors_stream_by_position", C, "the stream gives every fact you may see once, in order, within its window")
