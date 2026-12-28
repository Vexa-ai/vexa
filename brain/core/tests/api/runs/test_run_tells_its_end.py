"""A run tells how it ended, on its automation, where the operator reads it; and nothing of a run is among the records.
  1 done: state done, ok, and how many writes its steps made;
  2 a condition not met: done, «nothing to do», 0 writes, and the step after it never runs;
  3 refused in its second step: what the first step wrote stays, nothing after the refusal is written;
  4 none of these runs is a record: a card more makes one node more, and the worker writes no fact of a run on it."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from lib import *

C = Checks(); b = RunsBrain("core_runs_end")
SHUT = b.write([{"op": "node", "body": {"kind": "Card", "name": "the operator's own"}}])[0]["id"]
DONE, _ = b.automation("done", {"on": "create", "kind": "Card"},
                       [{"action": "write_fact", "on": "record", "body": {"kind": "one"}}, {"action": "write_fact", "on": "record", "body": {"kind": "two"}}])
IDLE, _ = b.automation("idle", {"on": "create", "kind": "Card"},
                       [{"action": "require", "on": "record", "field": "active", "value": True}, {"action": "write_fact", "on": "record", "body": {"kind": "never"}}])
HALF, _ = b.automation("half", {"on": "create", "kind": "Card"},
                       [{"action": "write_fact", "on": "record", "body": {"kind": "first"}}, {"action": "write_fact", "on": SHUT, "body": {"kind": "second"}},
                        {"action": "write_fact", "on": "record", "body": {"kind": "third"}}])
b.turn()
c = b.card("one"); b.settle(); out = said.getvalue()[-900:]

d = b.last_run(DONE) or {}
C.add("1 done: done, ok, two writes", d.get("state") == "done" and d.get("ok") is True and d.get("wrote") == 2, (d, out))
i = b.last_run(IDLE) or {}
C.add("2 a condition not met: done, «nothing to do», no write", i.get("state") == "done" and i.get("reason") == "nothing to do" and i.get("wrote") == 0, (i, out))
C.add("2 and the step after it never ran", b.facts(c, "never") == [], b.facts(c, "never"))
h = b.last_run(HALF) or {}
C.add("3 refused in its second step", h.get("state") == "refused", (h, out))
C.add("3 what its first step wrote stays, nothing after the refusal", len(b.facts(c, "first")) == 1 and b.facts(SHUT, "second") == [] and b.facts(c, "third") == [],
      (b.facts(c, "first"), b.facts(c, "third")))
nodes = b.w.one("SELECT count(*) FROM node"); c2 = b.card("two"); b.settle()
C.add("4 no run is a record: three more runs, and the only new node is the card", b.w.one("SELECT count(*) FROM node") == nodes + 1 and len(b.facts(c2, "one")) == 1,
      b.w.rows("SELECT left(body, 80) FROM node ORDER BY seq DESC LIMIT 3"))
C.add("4 the worker wrote no fact of a run on the card", b.w.one("SELECT count(*) FROM fact WHERE node = %s AND source IN ('worker', 'queue')", (c,)) == 0)
finish("runs_tell_their_end", C, "a run tells how it ended, and is no record", {}, "invented cards")
