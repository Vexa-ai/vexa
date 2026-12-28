"""One broken automation stops nobody.
  1 a change starts two automations, one of which is refused at every run: the other runs and writes;
  2 the next change: the other runs again, and the broken one is tried again, not given up silently."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from lib import *

C = Checks(); b = RunsBrain("core_runs_broken")
SHUT = b.write([{"op": "node", "body": {"kind": "Card", "name": "the operator's own"}}])[0]["id"]
BROKEN, _ = b.automation("broken", {"on": "create", "kind": "Card"}, [{"action": "write_fact", "on": SHUT, "body": {"kind": "x"}}])
GOOD, _ = b.automation("good", {"on": "create", "kind": "Card"}, [{"action": "write_fact", "on": "record", "body": {"kind": "seen"}}])
b.turn()

one = b.card("one"); b.settle()
C.add("1 the good one ran beside the broken one", len(b.facts(one, "seen")) == 1 and (b.last_run(BROKEN) or {}).get("state") == "refused",
      (b.facts(one, "seen"), b.last_run(BROKEN), said.getvalue()[-600:]))
two = b.card("two"); b.settle()
C.add("2 the next change runs too", len(b.facts(two, "seen")) == 1, said.getvalue()[-600:])
C.add("2 and the broken one was tried on it, once", len([r for r in b.runs(BROKEN) if r]) == 2, b.runs(BROKEN))
finish("runs_broken_stops_nobody", C, "one broken automation stops nobody", {}, "invented cards")
