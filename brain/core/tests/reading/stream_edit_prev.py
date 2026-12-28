"""The stream gives an edit its earlier body (prev) as the record's page does: core_edit_body, to whoever may change the record, and to
nobody else. Without it the worker sees no prev, judges every field changed, and fires change_on again on its own write
(api/runs/triggers.py body_before).
python3 core/tests/reading/stream_edit_prev.py"""
import json
from lib import *

w = World("core_stream_edit_prev"); C = Checks(); J = json.dumps
A, B = w.person(7101, J({"kind": "Person", "name": "anna"})), w.person(7102, J({"kind": "Person", "name": "bo"}))
N = w.run(A, "SELECT core_node_new(%s)::text", (J({"kind": "Card", "v": 1}),))[0][0]
w.run(A, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (B, N))            # B sees it, may not change it
w.run(A, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Card", "v": 2}), N))
w.run_owner(A, "SELECT core_change_seq(100000)")

def edits(who):
    return [r[0] for r in w.run(who, "SELECT body FROM core_change_read(0, NULL, ARRAY[%s]::uuid[], 1000) WHERE id IS NOT NULL", (N,))
            if r[0] and r[0].get("op") == "node.edit"]

ea, eb = edits(A), edits(B)
C.add("the edit is in the stream for the one who may change it", len(ea) == 1, ea)
prev = ea[0].get("prev") if ea else None
C.add("...with its earlier body, as on the page (core_edit_body)", prev is not None and json.loads(prev if isinstance(prev, str) else J(prev)).get("v") == 1, ea)
C.add("a see-only reader gets no earlier body", all("prev" not in e for e in eb), eb)
finish("stream_edit_prev", C, "edit prev in the stream: %s" % ("given" if prev is not None else "missing"))
