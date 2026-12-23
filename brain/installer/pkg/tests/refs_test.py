"""python3 installer/pkg/tests/refs_test.py · pkg.refs over every package of the tree: what each refers to has an owner, but for the list
in pkg/unowned.json, and that list holds nothing the packages no longer refer to (it only gets shorter; empty, it goes)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import OPEN, FULL as PACKAGES

from pkg import refs
from pkg.compiler import compile_package
from pkg.disk import from_disk
from pkg.install import UNOWNED, folder_names, owners
from fake import FakeBrain

failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  " + str(why)[:1500]))


ROOTS = [PACKAGES]
SOURCES = from_disk(*ROOTS)
FakeBrain.of_kind = getattr(FakeBrain, "of_kind", lambda self, kind: [])
parts = {name: compile_package(SOURCES, name) for name in sorted(SOURCES.names())}
found = {name: owners(FakeBrain(), refs.references(p), refs.names(p), SOURCES)[0] for name, p in parts.items()}
known = json.load(open(UNOWNED))
here = {n: refs_ for n, refs_ in known.items() if n in parts}     # the list names packages kept elsewhere too: only those of this folder are read
check("what nobody declares, package by package, is exactly what pkg/unowned.json lists of them", {n: f for n, f in found.items() if f} == here,
      {"new": {n: sorted(set(f) - set(known.get(n, ()))) for n, f in found.items() if set(f) - set(known.get(n, ()))},
       "gone, take them off the list": {n: sorted(set(k) - set(found.get(n, ()))) for n, k in here.items() if set(k) - set(found.get(n, ()))}})
check("the list names Billing, Calendar and Meetings alone, 16 references: it never grows", set(known) <= {"billing", "calendar", "meetings"}
      and sum(map(len, known.values())) <= 16 and all(known.values()), known)
spec = folder_names(SOURCES)
for name, p in parts.items():       # the cheap reading of a source says nothing the compile does not
    extra = {x for x in spec[name][0] - refs.names(p) if x[0] in ("connection", "account", "link")}
    check("%s: the connections, account keys and link codes its source declares are those it compiles to" % name, not extra, extra)
sorts = {sort for p in parts.values() for sort, _ in refs.references(p)}
check("every sort of reference is found somewhere in the packages", sorts >= {"record", "kind", "connection", "tool", "account", "link", "identity"}, sorts)
print("refs_test: %d failed" % failures)
sys.exit(1 if failures else 0)
