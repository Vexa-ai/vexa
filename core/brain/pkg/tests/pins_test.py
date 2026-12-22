"""The broker's pin file against the packages (pkg/pins.py): python3 pkg/tests/pins_test.py, or python3 -m pkg.tests.pins_test
from open/. Small fixtures first: what --write may refresh (hashes), and what it names and leaves to a reviewer (a call or caller no
package declares, another host, key header or identity, a call nobody pinned asks for). Then the real pin file and packages: every
pinned id, hash and identity is what the packages declare."""
import copy
import json
import os
import sys
import tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from pkg import pins

bad = []


def check(what, ok, got=None):
    print("%s %s%s" % ("PASS" if ok else "FAIL", what, "" if ok else " · got %r" % (got,)))
    if not ok:
        bad.append(what)


AUTO, MAPPING, ME, OTHER = ("%08d-0000-4000-8000-000000000000" % n for n in (1, 2, 3, 4))
CALL = {"method": "GET", "path": "/items", "keep": ["id"]}
CONNECTION = {"kind": "Connection", "name": "example", "host": "api.example.test", "calls": {"items.list": CALL}, "hook": {"keep": ["id"]}}
READER = {"kind": "Automation", "run_as": ME, "steps": [{"action": "request", "connection": "example", "call": "items.list", "mapping": MAPPING}]}
ITEMS = {"kind": "Mapping", "each": "data[*]"}
PIN = {"host": "api.example.test", "key_header": None, "hook": pins.digest(CONNECTION["hook"]), "service": {
    "calls": {"items.list": pins.digest(CALL)}, "run_as": ME,
    "callers": {AUTO: {"sha256": pins.digest(READER), "mapping": MAPPING, "mapping_sha256": pins.digest(ITEMS)}}}}


def judged(pin=None, connection=CONNECTION, records=None, unpackaged=()):
    return pins.compare({"example": pin or PIN}, {"example": connection} if connection else {},
                        {AUTO: READER, MAPPING: ITEMS} if records is None else records, set(unpackaged))


check("a pin that is what the package declares passes", judged() == ([], []), judged())

changed = dict(READER, trigger={"every": 60})
wrong, stale = judged(records={AUTO: changed, MAPPING: ITEMS})
check("a changed automation is stale, and only its hash", wrong == [] and [(p, n) for _, _, p, n in stale] == [(pins.digest(READER), pins.digest(changed))],
      (wrong, stale))
text = json.dumps({"connections": {"example": PIN}}, indent=1)
again = json.loads(pins.refreshed(text, stale))["connections"]["example"]
check("refreshed, it passes", judged(again, records={AUTO: changed, MAPPING: ITEMS}) == ([], []))
check("refreshing changes nothing else", pins.refreshed(text, stale).replace(pins.digest(changed), pins.digest(READER)) == text)
for what, connection, records in (
        ("call", dict(CONNECTION, calls={"items.list": dict(CALL, keep=["id", "name"])}), None),
        ("hook", dict(CONNECTION, hook={"keep": ["id", "name"]}), None),
        ("mapping", CONNECTION, {AUTO: READER, MAPPING: dict(ITEMS, key="id")})):
    wrong, stale = judged(connection=connection, records=records)
    check("a changed %s is stale" % what, wrong == [] and len(stale) == 1, (wrong, stale))


def edited(**service):
    pin = copy.deepcopy(PIN)
    pin["service"].update(service)
    return pin


for what, said, args in (
        ("another host", "host is not the pinned one", {"connection": dict(CONNECTION, host="api.attacker.example")}),
        ("another key header", "key_header is not the pinned one", {"connection": dict(CONNECTION, key_header="X-Key")}),
        ("another identity", "runs as another identity", {"records": {AUTO: dict(READER, run_as=OTHER), MAPPING: ITEMS}}),
        ("a caller no package declares", "no package declares this automation", {"records": {MAPPING: ITEMS}}),
        ("a Connection no package declares", "no package declares this Connection", {"connection": None}),
        ("a caller that no longer reads it", "exactly one declared mapping", {"records": {AUTO: dict(READER, steps=[]), MAPPING: ITEMS}}),
        ("a call no longer declared", "no longer declared", {"connection": dict(CONNECTION, calls={})}),
        ("a hook no longer declared", "no longer declared", {"connection": {k: v for k, v in CONNECTION.items() if k != "hook"}}),
        ("a pinned call nobody asks for", "no pinned caller asks for it",
         {"pin": edited(calls={"items.list": pins.digest(CALL), "more.list": pins.digest(CALL)}),
          "connection": dict(CONNECTION, calls={"items.list": CALL, "more.list": CALL})})):
    wrong, _ = judged(**args)
    check(what + " is a reviewer's", any(said in w for _, w in wrong), wrong)
check("a caller's own run_as stands in place of the pin's",
      judged(edited(run_as=OTHER, callers={AUTO: dict(PIN["service"]["callers"][AUTO], run_as=ME)})) == ([], []))
check("a Connection with no package yet is left alone", judged(connection=None, unpackaged=["example"]) == ([], []))
try:
    pins.refreshed('{"connections": {"x": {"p": "a", "q": "a"}}}', [("x", "one", "a", "b"), ("x", "two", "a", "c")])
    check("one pinned value for two records is refused", False)
except ValueError:
    check("one pinned value for two records is refused", True)

with tempfile.TemporaryDirectory() as repo:
    os.makedirs(os.path.join(repo, os.path.dirname(pins.PINS)))
    both = {"installer": ME, "connections": {"example": PIN, "gone": dict(PIN, host="api.gone.test")}}
    with open(os.path.join(repo, pins.PINS), "w") as f:
        json.dump(both, f)
    real, pins.declared = pins.declared, lambda root, installer: ({"example": CONNECTION}, {AUTO: changed, MAPPING: ITEMS})
    said = []
    code = pins.main(["--write"], repo=repo, out=said.append)
    pins.declared = real
    with open(os.path.join(repo, pins.PINS)) as f:
        after = json.load(f)["connections"]
check("--write refreshes one Connection and leaves the one a reviewer must settle, with exit 1",
      code == 1 and after["gone"] == both["connections"]["gone"]
      and after["example"]["service"]["callers"][AUTO]["sha256"] == pins.digest(changed), said)

# Pinned and declared by no package, kept until the broker's own count shows nobody uses them. The change
# that drops them from the pin file empties this list: a line that is settled, or a new one, fails here.
HELD = ["pins: stripe-payments caller b1d7fad4-b473-811b-b7c3-0ea55469cdb2: no package declares this automation",
        "pins: stripe-payments caller e37141ed-3670-83c7-bfa7-19588cf59844: no package declares this automation",
        "pins: stripe-payments: call customers.list is pinned and no pinned caller asks for it",
        "pins: stripe-payments: call invoices.list is pinned and no pinned caller asks for it",
        "pins: stripe-payments: call payments.list is pinned and no pinned caller asks for it"]
said = []
pins.main([], out=said.append)
check("the real pin file is what the packages declare", said == HELD, said)
print("pins: %s" % ("FAIL" if bad else "PASS"))
sys.exit(1 if bad else 0)
