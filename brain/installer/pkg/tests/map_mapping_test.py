"""The SDK's spelling of the core's map step (automation.v1 rule 27) and of the Mapping keys it applies (mapping.v1, 12 Dec 2026):
do.map(mapping=<a Mapping>, from_=copy(fact.body)) compiles to {"action": "map", "mapping": "@seed:mapping:...", "from": {...}};
a Mapping may say write = "fields" and rules = {...}, a node key {space, prefix}, and an account node "in" whose hop names
own_identity() (the identity the package's automations run as). Each body is checked by the core's own checker at build.
python3 installer/pkg/tests/map_mapping_test.py"""
import os, sys
from ast import parse
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
from pkg.words import automation as A
from pkg.words.mapping import mapping_body
from pkg.words.readers import read_package
from pkg.read import Refused

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:400]))

RUN_AS = "@seed:automation-identity:00000000-0000-4000-8000-0000000000aa"
SRC = '''"""t"""
from pkg import Package, Automation, Mapping, do, fact, copy, seed, fact_on, own_identity, Key

USER = Key("t:accounts", "account_by_user", via="person", by=own_identity())


class EventFields(Mapping):
    """an event's fields onto the record at item:<id>, in the person's own Items"""
    key = "data.id"
    node = {"in": {"account": "items", "of": USER(copy(fact.body.data.user)), "grant": "t-feed"},
            "kind": "Item", "match": "uid", "key": {"space": seed("t:group"), "prefix": "item"}}
    write = "fields"
    fields = {"status": "data.status", "lang": "data.lang"}
    rules = {"status": {"newer": "status_at", "at": "created_at"}, "lang": {"once": True}}
%s

class MapIt(Automation):
    """an event maps onto its record"""
    scope = seed("operator:concern/t")
    trigger = fact_on(kind="Connection", fact_kind="hook")
    when = [fact.connection == "t-feed", fact.body.event_type == "item.changed"]
    steps = [do.map(mapping=EventFields, from_=copy(fact.body))]
    interval = 3600


package = Package("T", "1.0.0")
'''


def names(word):
    return {"EventFields": "@seed:mapping:t/event-fields"}.get(word)


def load(extra=""):
    return read_package("t", {"package.py": (SRC % extra).encode()})


p = load()
m = mapping_body(p.mappings["EventFields"], names, "EventFields", RUN_AS)
check("1 a Mapping's write, rules and node key compile as written", m["write"] == "fields"
      and m["rules"] == {"status": {"newer": "status_at", "at": "created_at"}, "lang": {"once": True}}
      and m["node"]["key"] == {"space": "@seed:t:group", "prefix": "item"}, m)
check("2 an account node.in: its hop, a Key with by=own_identity(), is the identity the automations run as",
      m["node"]["in"] == {"account": "items", "grant": "t-feed", "of": {"key": {"copy": "fact.body.data.user"}, "space": "@seed:t:accounts",
                                                                      "prefix": "account_by_user", "via": "person", "by": RUN_AS}}, m["node"]["in"])
check("3 the core's mapping checker takes it (A.check, as the build runs it)", A.check(m, "mapping") is None, A.check(m, "mapping"))
b, _ = A.automation_body(p.automations["MapIt"], names, RUN_AS)
check("4 do.map(mapping=, from_=) compiles to the core's map step", b["steps"] == [{"action": "map", "mapping": "@seed:mapping:t/event-fields",
                                                                                  "from": {"copy": "fact.body"}}], b["steps"])
try:
    mapping_body(p.mappings["EventFields"], names, "EventFields"); no_run_as = False
except Refused:
    no_run_as = True
check("5 own_identity() in a Mapping with no identity to name: refused", no_run_as)
BAD = '\n\nclass Bad(Mapping):\n    """x"""\n    key = "id"\n    node = {"in": seed("x"), "kind": "Item", "match": "uid"}\n    fields = {"a": "a"}\n    rules = {"a": {"once": True}}\n'
try:
    mapping_body(load(BAD).mappings["Bad"], names, "Bad", RUN_AS); refused = False
except Refused:
    refused = True
check("6 rules without write fields: the core's checker refuses it at build", refused)
other = load().automations["MapIt"]
other.lines["trigger"] = parse('change_on(kind="Item")', mode="eval").body
try:
    A.automation_body(other, names, RUN_AS); refused = False
except Refused:
    refused = True
check("7 a map step under another trigger than the hook fact: refused at build (rule 27)", refused)
sys.exit(failed > 0)
