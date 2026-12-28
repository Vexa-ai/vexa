"""A fact step may copy the written fact's source from a field of the record that started it, only as «review:» or «build:» and then
3 to 200 plain characters. Any other value refuses the run and writes nothing; without a source the fact is the automation's.
  1 review:… and build:… are copied, and the fact is by the automation's identity;
  2 another prefix, a space, too long, a number: refused, nothing written;
  3 no source asked: the fact's source is automation:<id>."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from lib import *

C = Checks(); b = RunsBrain("core_runs_source")
ON = {"on": "create", "kind": "Card"}
COPY, ME = b.automation("copy", ON, [{"action": "write_fact", "on": "record", "body": {"kind": "gate"}, "source": {"copy": "record.source"}}])
PLAIN, _ = b.automation("plain", ON, [{"action": "write_fact", "on": "record", "body": {"kind": "note"}}])
b.turn()

def gate(value):
    c = b.card("with %r" % (value,), source=value); b.settle(); return c, b.facts(c, "gate")

for v in ("review:pr-17", "build:ci/run/123", "review:" + "a" * 200):
    c, f = gate(v)
    C.add("1 %s… is copied, by the automation's identity" % v[:12], len(f) == 1 and f[0][1] == v and f[0][2] == ME, (f, said.getvalue()[-500:]))
for v, what in (("broker:x/abc", "the broker's prefix"), ("REVIEW:abc", "another case"), ("review:ab c", "a space"),
                ("review:" + "a" * 201, "too long"), ("review:ab", "too short"), (42, "a number")):
    c, f = gate(v)
    C.add("2 %s: refused, nothing written" % what, f == [] and (b.last_run(COPY) or {}).get("state") == "refused", (f, b.last_run(COPY)))
note = b.facts(c, "note")
C.add("3 no source asked: automation:<id>", len(note) == 1 and note[0][1] == "automation:%s" % PLAIN, note)
finish("runs_fact_source", C, "a fact's source is copied only in its fixed forms", {}, "invented cards")
