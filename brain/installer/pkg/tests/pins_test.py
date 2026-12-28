"""The broker's pin file against the packages (pkg/release/outside_list.py): python3 installer/pkg/tests/pins_test.py, or python3 -m pkg.tests.pins_test
from open/. Small fixtures first: what --write may refresh (hashes), and what it names and leaves to a reviewer (a call or caller no
package declares, another host, key header or identity, a call nobody pinned asks for). Then the list the broker's image ships."""
import copy
import json
import shutil
import os
import sys
import tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from pkg.release import outside_list as pins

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

with tempfile.TemporaryDirectory() as top:
    repo = os.path.join(top, "brain")
    os.makedirs(os.path.join(repo, os.path.dirname(pins.PINS[0])))
    both = {"installer": ME, "connections": {"example": PIN, "gone": dict(PIN, host="api.gone.test")}}
    with open(os.path.join(repo, pins.PINS[0]), "w") as f:
        json.dump(both, f)
    real, pins.declared = pins.declared, lambda root, installer: ({"example": CONNECTION}, {AUTO: changed, MAPPING: ITEMS})
    said = []
    code = pins.main(["--write"], repo=repo, out=said.append)
    pins.declared = real
    with open(os.path.join(repo, pins.PINS[0])) as f:
        after = json.load(f)["connections"]
check("--write refreshes one Connection and leaves the one a reviewer must settle, with exit 1",
      code == 1 and after["gone"] == both["connections"]["gone"]
      and after["example"]["service"]["callers"][AUTO]["sha256"] == pins.digest(changed), said)

ASKS = '''"""Asks: the feed's list read, as a step another package may use"""
from pkg import StepTemplate, do, Package
from feed import Feed, FeedItems


class ReadFeed(StepTemplate):
    """the feed's own list read"""
    steps = [do.request(connection=Feed, call="items.list", as_="self", mapping=FeedItems)]


package = Package("Asks", "1.0.0", uses={"Feed": "^1.0"})
'''
READS = '''"""Reads: an automation whose only step is another package's template"""
from pkg import Automation, every, do, Package
from feed import Inbox
from asks import ReadFeed


class ReadAgain(Automation):
    """the feed's list read again through a template"""
    scope = Inbox
    trigger = every(3600)
    steps = [do.use(ReadFeed)]
    interval = 3600


package = Package("Reads", "1.0.0", uses={"Feed": "^1.0", "Asks": "^1.0"})
'''
with tempfile.TemporaryDirectory() as root:
    HERE = os.path.dirname(os.path.abspath(__file__))
    for folder, at in (("0_base", os.path.join(pins.REPO, "packages", "base")), ("0_shell", os.path.join(pins.REPO, "packages", "shell")),
                       ("1_feed", os.path.join(HERE, "packages", "feed"))):
        shutil.copytree(at, os.path.join(root, folder))
    for folder, source in (("2_asks", ASKS), ("3_reads", READS)):
        os.makedirs(os.path.join(root, folder))
        with open(os.path.join(root, folder, "package.py"), "w") as f:
            f.write(source)
    connections, records = pins.declared(root, ME)
    reads = [one for one in records.values() if one.get("name") == "the feed's list read again through a template"]
    feed = pins.show("example-feed", connections, records) if "example-feed" in connections else {"callers": {}}
    caller = {"run_as": OTHER, "callers": feed["callers"], "calls": feed.get("calls", {})}   # each caller names its own run_as
    pin = {"host": feed.get("host"), "key_header": feed.get("key_header"), "service": caller}
check("an automation whose request comes from another package's template is read, and its pin compares clean",
      len(reads) == 1 and sorted(c["name"] for c in feed["callers"].values()) == sorted([reads[0]["name"], "the feed's own list read again, so a missed event is corrected"])
      and pins.compare({"example-feed": pin}, connections, records, set()) == ([], []), (len(reads), feed))

said = []
check("the list the image ships agrees with the packages here", pins.main([], out=said.append) == 0 and said == [], said)
with tempfile.TemporaryDirectory() as d:
    own = os.path.join(d, "pins.json")
    with open(own, "w") as f:
        json.dump({"connections": {"example": PIN}}, f)
    os.environ["VEXA_CONNECTIONS_PINS_FILE"] = own
    said = []
    check("a deployment's own list is read; callers with no installer named are refused", pins.main([], out=said.append) == 1 and "installer" in said[0], said)
    del os.environ["VEXA_CONNECTIONS_PINS_FILE"]
print("pins: %s" % ("FAIL" if bad else "PASS"))
sys.exit(1 if bad else 0)
