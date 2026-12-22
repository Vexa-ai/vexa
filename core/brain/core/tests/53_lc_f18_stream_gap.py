"""F18 · erase deletes facts in place, and the stream has no gap mark (lifecycle-as-built § 3 F18).
Erase deletes the facts on its set and every fact the person wrote elsewhere (13:54, 13:56). The stream is a window over fact.tx
(19-fact-tx.sql, 34:51-63) read through core_stream, as brain-api's /v1/stream does (core/api/flow.py): a deleted fact is simply
not there, and nothing in the window says something was taken out.
Here R reads Q's note N. R opens a stream cursor (core_stream_mark, as flow.stream with no cursor); Q writes one fact on N and P
(a co-owner) two; P erases themselves; R reads the window. I3 requires R to get P's two facts or a mark that facts were removed
(on N, or anywhere R may see). Q's fact is the control: the window covers the writes. Expected to FAIL today."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_lc_f18")
P = person(w, 2, "P (writer, erased)"); Q = person(w, 3, "Q (owner)"); R = person(w, 4, "R (reader)")
N = new(w, Q, {"kind": "Note", "text": "Q's note"})
w.link(Q, P, N, CHANGE); w.link(Q, R, N, SEE)
lo = w.run(R, "SELECT h::text FROM core_stream_mark()")[0][0]                       # R's cursor, before the writes
w.run(Q, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'note')", (N, J({"kind": "comment", "text": "from Q"})))
for i in range(2):
    w.run(P, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'note')", (N, J({"kind": "comment", "text": "from P %d" % i})))
st, rc = erase(w, P)
C.add("setup: the erase ran", st == "done", (st, rc))
hi = w.run(R, "SELECT h::text FROM core_stream_mark()")[0][0]
read = lambda nodes: w.run(R, "SELECT id, node::text, source, by::text, body FROM core_stream(%s::numeric, %s::numeric, now(), 0, %s::uuid[], 1000)",
                           (lo, hi, nodes))
on_n, every = read([N]), read(None)
by_q = [e for e in on_n if e[3] == Q and e[2] == "note"]
by_p = [e for e in on_n if e[3] == P]
gap = lambda ev: [e for e in ev if e[2] == "erase" or (isinstance(e[4], dict) and (e[4].get("op") in ("erase", "gap", "removed") or e[4].get("kind") in ("gap", "removed")))]
C.add("setup: the window covers the writes (R reads Q's fact)", len(by_q) == 1, len(by_q))
C.add("F18: a reader whose cursor predates the erase gets the erased facts or a mark that facts were removed (I3)", len(by_p) == 2 or gap(every),
      num("2 facts by P, or >= 1 gap mark", "%d facts by P, %d gap marks on N, %d anywhere R may see (%d events in R's window)"
          % (len(by_p), len(gap(on_n)), len(gap(every)), len(every))))
numbers.update(written_by_p=2, read_by_p=len(by_p), control_read=len(by_q), gap_marks_on_node=len(gap(on_n)), gap_marks_anywhere=len(gap(every)), events_in_window=len(every))

finish("53_lc_f18_stream_gap", C, "F18: erase deletes facts in place, and the stream has no gap mark", numbers,
       "one fresh database on the stand; the stream read through core_stream as R, as flow.stream reads it; acts as core_app")
