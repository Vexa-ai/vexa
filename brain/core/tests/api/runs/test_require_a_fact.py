"""A require step may name a fact kind: value null goes on only when the record has no fact of that kind, «exists» only when it has
one. Either way the require itself writes nothing.
  1 a card with no «result»: the «null» automation writes, the «exists» one has nothing to do;
  2 a card with a «result»: the other way round."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from lib import *

C = Checks(); b = RunsBrain("core_runs_require")
ON = {"on": "create", "kind": "Card"}
NONE, _ = b.automation("none", ON, [{"action": "require", "on": "record", "fact": "result", "value": None}, {"action": "write_fact", "on": "record", "body": {"kind": "had_none"}}])
b.turn()

bare = b.card("bare"); b.settle()
C.add("1 no fact of the kind: null goes on", len(b.facts(bare, "had_none")) == 1, (b.last_run(NONE), said.getvalue()[-600:]))

# the «exists» automation is made once the second card carries its fact, so it is started by the fact
HAS, _ = b.automation("has", {"on": "fact", "kind": "Card", "fact_kind": "result"},
                      [{"action": "require", "on": "record", "fact": "result", "value": "exists"}, {"action": "write_fact", "on": "record", "body": {"kind": "had_one"}}])
b.turn()
full = b.card("full"); b.settle()
C.add("2 a card made without a result, later given one: null wrote on it once, before", len(b.facts(full, "had_none")) == 1, b.facts(full, "had_none"))
b.write([{"op": "fact", "node": full, "body": {"kind": "result"}, "source": "mcp"}]); b.settle()
C.add("2 the fact is there: «exists» goes on", len(b.facts(full, "had_one")) == 1, (b.last_run(HAS), said.getvalue()[-600:]))
C.add("1 the bare card has no result: «exists» wrote nothing there", b.facts(bare, "had_one") == [])
C.add("the require steps wrote nothing of their own", b.w.one("SELECT count(*) FROM fact WHERE node IN (%s, %s) AND body->>'kind' NOT IN ('had_none', 'had_one', 'result') AND source NOT IN ('core', 'mcp')",
                                                                 (bare, full)) == 0, b.w.rows("SELECT body, source FROM fact WHERE node IN (%s, %s)", (bare, full)))
finish("runs_require_a_fact", C, "a require on a fact kind goes on only as it says", {}, "invented cards")
