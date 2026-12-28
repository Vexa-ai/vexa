"""An automation writes as its own identity, and only where that identity may write.
  1 a card is made: the automation's fact on it is by the automation's identity, not by the operator;
  2 a step that writes on a record the identity may not change: the run is refused and that record is as before;
  3 and the operator reads that refusal on the automation."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from lib import *

C = Checks(); b = RunsBrain("core_runs_identity")
SHUT = b.write([{"op": "node", "body": {"kind": "Card", "name": "the operator's own"}}])[0]["id"]
NOTE, ME = b.automation("note", {"on": "create", "kind": "Card"}, [{"action": "write_fact", "on": "record", "body": {"kind": "seen"}}])
REACH, _ = b.automation("reach", {"on": "create", "kind": "Card"}, [{"action": "write_fact", "on": SHUT, "body": {"kind": "reached"}}])
b.turn()

c = b.card("one"); b.settle()
seen = b.facts(c, "seen")
C.add("1 the automation's fact is written by its own identity", len(seen) == 1 and seen[0][2] == ME, (seen, said.getvalue()[-600:]))
C.add("1 and never by the operator", all(f[2] != b.op for f in seen), seen)

C.add("2 where the identity may not write, nothing is written", b.facts(SHUT, "reached") == [], b.facts(SHUT, "reached"))
last = b.last_run(REACH)
C.add("3 the operator reads the run as refused", last is not None and last.get("state") == "refused", (last, b.runs(REACH), said.getvalue()[-600:]))
finish("runs_writes_as_its_identity", C, "an automation writes as its own identity and only where it may", {}, "invented cards")
