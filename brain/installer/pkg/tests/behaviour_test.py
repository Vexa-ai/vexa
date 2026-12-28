"""python3 installer/pkg/tests/behaviour_test.py · Flows, keys, Connections and Automations, end to end, with no brain.

Feed (installer/pkg/tests/packages/feed) is put in force on Base in the stand-in brain: a Type on a Flow, made from outside with its key; a
Connection; a Mapping; and the automations that map its events. Each compiled part is checked against its sealed contract, then
everything the compiler must refuse is tried.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import OPEN, FULL as PACKAGES, SAMPLES

import jsonschema

from pkg.release import compile_package
from pkg.words.connection import DEFAULT_TIER
from pkg.read import from_disk
from pkg.read import Refused
from in_memory import brain_with, changed, look, put, records

SOURCES = from_disk(PACKAGES, SAMPLES)
CONTRACTS = os.path.join(OPEN, "shared", "contracts")
sys.path.append(OPEN)
from core.api.language import check as core                                                     # the core's own checker

failures = 0


def check(name, ok, why=""):
    global failures
    failures += not ok
    print(("ok  " if ok else "FAIL"), name, "" if ok else why)


def refusal(run):
    try:
        run()
        return None
    except Refused as e:
        return str(e)


def edited(name, *changes):
    def sources(folder):
        files = SOURCES(folder)
        if folder != name:
            return files
        source = files["package.py"]
        for old, new in changes:
            assert old in source, old
            source = source.replace(old, new, 1)
        return dict(files, **{"package.py": source})
    return sources


def refused_feed(*changes):
    return refusal(lambda: compile_package(edited("feed", *changes), "feed")) or ""


def refused_base(*changes):
    return refusal(lambda: compile_package(edited("base", *changes), "base")) or ""


def schema_check(contract, ref, value):
    schema = json.load(open(os.path.join(CONTRACTS, contract)))
    root = {"$defs": schema.get("$defs", {}), "$ref": ref} if ref != "#" else schema
    return [e.message for e in jsonschema.Draft202012Validator(root).iter_errors(value)]


base = compile_package(SOURCES, "base")
feed = compile_package(SOURCES, "feed")
part = lambda parts, path: json.loads(parts[path])


# ── Slice A · Flow ─────────────────────────────────────────────────────────────────────────────────────────────────────────

item = part(feed, "types/Item.json")
kind = part(feed, "kinds/Item.json")
check("Flow: a Type on it carries stage (its stages), due and the Flow's fields",
      item["fields"]["stage"] == {"values": ["draft", "out", "gone"], "required": True} and "due" in item["fields"]
      and item["fields"]["note"] == {"max": 200} and item["flow"] == "Review", item["fields"])
check("Flow: the Kind/2 fits kind.v1", not schema_check("kind.v1/kind.schema.json", "#", kind), schema_check("kind.v1/kind.schema.json", "#", kind))
check("Flow: the Kind/2 checks the stage's moves, leaving out a move that needs an act (G6, G29): nobody may make it yet",
      kind["moves"] == {"field": "stage", "start": ["draft"], "to": {"draft": ["out"], "gone": ["draft", "out"]}}, kind["moves"])
flow = kind["base"]["flow"]
check("Flow: what kind.v1 cannot check rides on the Kind/2 as data: stages, stall, who, act, edit",
      flow["stages"]["draft"] == {"kind": "active", "start": True, "stall": 48} and flow["moves"]["pull"]["who"] == "the group"
      and flow["moves"]["send"] == {"from": ["draft"], "to": "out", "act": "Publish", "approval": "confirm"}
      and flow["edit"] == {"note": ["draft"]}, flow)
check("Flow: Kind/2 is warn by default for a package above Base", "mode" not in kind)
check("Flow: the release's own setup carries the Kind", part(feed, "setup.json")["kinds"] == ["Item"]
      and part(feed, "kinds/Item.json.seed.json")["in"] == ["@seed:setup:feed/1.0.0"])
pull, drop = part(feed, "tools/pull_review.json"), part(feed, "tools/drop_review.json")
check("Flow: each move with no act is a tool that names its record by id and rev, for the Kind to check",
      "on" not in pull and "when" not in pull and pull["input_schema"]["required"] == ["record", "rev"]
      and drop["input_schema"]["required"] == ["from", "record", "rev"], (pull, drop))
check("Flow: a move from several stages takes the one the agent read, as from, limited to those stages",
      drop["input_schema"]["properties"]["from"]["enum"] == ["draft", "out"]
      and drop["calls"][0]["patch"][1] == {"path": ["stage"], "is": {"$in": "from"}}, drop["calls"])
check("Flow: the tool moves the stage only of an Item and from the stage it leaves (checked as the core writes), and records the "
      "move as a fact", pull["calls"] == [
    {"op": "edit", "id": {"$in": "record"}, "rev": {"$in": "rev"},
     "patch": [{"check": {"op": "eq", "args": [{"$field": "kind"}, "Item"]}, "say": "only a record of kind Item moves through Review"},
               {"path": ["stage"], "is": "out"}, {"path": ["stage"], "set": "draft"}]},
    {"op": "fact", "node": {"$in": "record"}, "body": {"kind": "moved", "move": "pull", "to": "draft"},
     "source": "tool:pull_review"}], pull["calls"])
check("Flow: a move that needs an act has no tool", "tools/send_review.json" not in feed)
check("Flow: the move tools name their record, so they are offered: in the setup; add_part, on the open record, too (the core fills $open)",
      not part(feed, "release.json").get("held")
      and {"drop_review", "pull_review"} <= set(part(feed, "setup.json").get("tools", [])), part(feed, "release.json").get("held"))
installed_kind = part(base, "kinds/Installed.json")
check("Base: its own kinds land in refuse", installed_kind["mode"] == "refuse"
      and not schema_check("kind.v1/kind.schema.json", "#", installed_kind))

base_vocab = {name: spec for name, (word, spec) in __import__("pkg.words.readers", fromlist=["read_package"]).read_package(
    "base", SOURCES("base")).vocab.items()}
codes = [spec["code"] for spec in base_vocab.values() if "code" in spec]
check("Links: About, In, Supersedes, With have codes of 100 or more, never 110, each its own",
      {n: base_vocab[n].get("code") for n in ("About", "In", "Supersedes", "With")} == {"About": 103, "In": 133, "Supersedes": 113, "With": 134}
      and all(c >= 100 and c != 110 for c in codes) and len(set(codes)) == len(codes), codes)
check("Links: PartOf is the core's in and owned_by", base_vocab["PartOf"] == {"core": ["in", "owned_by"]})
add_part = part(feed, "tools/add_part.json")
check("Links: a tool's PartOf link writes in and owned_by, and needs change on the part",
      [c["kind"] for c in add_part["calls"]] == ["in", "owned_by"] and add_part.get("needs_change"), add_part)
check("Acts: Erase, Send, Spend, Publish; no Grant",
      sorted(n for n, s in base_vocab.items() if s.get("needs")) == ["Erase", "Publish", "Send", "Spend"])

merge = part(base, "tools/merge.json")
check("Merge: a Base tool; it supersedes the other and writes merged on it, so it needs change on both",
      [c["op"] for c in merge["calls"]] == ["link", "fact"] and merge["calls"][0]["kind"] == 113
      and merge["calls"][1]["node"] == {"$in": "other"} and merge["calls"][1]["body"] == {"kind": "merged", "into": {"$open": "id"}}
      and merge.get("needs_change"), merge)
check("Merge: the other is a record of the open record's Type, never the open one (like_open)", merge["like_open"] == ["other"]
      and merge["input_schema"]["properties"]["other"]["description"] == "the id of another record of the open record's Type")
check("refused: Ref(it) on a tool that names no open record", "Ref(it)" in refused_base((b"    on = Node\n    other = Ref(it", b"    other = Ref(it")))

REFUSED_A = [
    ("a move from no stage", [(b'pull = Move(frm="out"', b'pull = Move(frm="nowhere"')], "no stage of Review"),
    ("stall hours on a resting stage", [(b'out = Stage("resting")', b'out = Stage("resting", stall=4)')], "active stage only"),
    ("a Flow with no final stage", [(b'gone = Stage("final")', b'gone = Stage("resting")')], "final stage"),
    ("a stage no move reaches", [(b'gone = Stage("final")', b'gone = Stage("final")\n    lost = Stage("active")')], "no move reaches lost"),
    ("a move out of a final stage", [(b'pull = Move(frm="out"', b'pull = Move(frm="gone"')], "leaves a final stage"),
    ("who that may only see", [(b'who=TheGroup', b'who=Everyone'), (b'from base import Named,', b'from base import Everyone, Named,')], "never move"),
    ("an act Base does not declare", [(b'act=Publish', b'act=TheGroup')], "no Act"),
    ("a Flow that adds stage", [(b'note = Field(max=200, edit=["draft"])', b'stage = Field(max=20)')], "Base's on every Flow"),
    ("edit naming no stage", [(b'edit=["draft"]', b'edit=["later"]')], "edit lists stages"),
    ("a Type field the Flow also adds", [(b'uid = Field(max=64, required=True', b'note = Field(max=9)\n    uid = Field(max=64, required=True')], "also the Flow"),
    ("flow naming no Flow", [(b'    flow = Review', b'    flow = Item')], "no Flow"),
]
for name, changes, why in REFUSED_A:
    message = refused_feed(*changes)
    check("refused: " + name, why in message, message or "compiled")
check("refused: a link code below 100", "never 110" in refused_base((b"code = 133", b"code = 50")))
check("refused: link code 110", "never 110" in refused_base((b"code = 133", b"code = 110")))
check("refused: a LinkKind with a code and core links", "a code of its own" in refused_base((b'core = ["in", "owned_by"]', b'core = ["in"]\n    code = 140')))
check("refused: a core link other than in and owned_by", "core names" in refused_base((b'core = ["in", "owned_by"]', b'core = ["member"]')))

# do.edit(field=arg.f, value=arg.v): one field the agent names, from the list its input declares (the core checks the enum)
REAL = from_disk(PACKAGES)
edit_person = json.loads(compile_package(REAL, "people")["tools/edit_person.json"])
check("edit one field: a patch at the path the agent names, the value it gives",
      edit_person["calls"] == [{"op": "edit", "id": {"$in": "person"}, "rev": {"$in": "rev"},
                                "patch": [{"path": [{"$in": "field"}], "set": {"$in": "value"}}]}], edit_person["calls"])
PERSON_FIELDS = re.search(rb'class EditPerson\b.*?\n    field = Field\(values=(\[[^\]]*\])', REAL("people")["package.py"], re.S).group(1)
check("edit one field: the field is one of the Person's declared fields, never kind",
      edit_person["input_schema"]["properties"]["field"]["enum"] == json.loads(PERSON_FIELDS) and "kind" not in json.loads(PERSON_FIELDS),
      edit_person["input_schema"]["properties"]["field"]["enum"])


def people_with(old, new):
    def sources(folder):
        files = REAL(folder)
        return dict(files, **{"package.py": files["package.py"].replace(old, new, 1)}) if folder == "people" else files
    return refusal(lambda: compile_package(sources, "people")) or ""


check("refused: a field input with no values list", "never kind" in people_with(
    b'field = Field(values=' + PERSON_FIELDS + b', required=True',
    b'field = Field(max=40, required=True'))
check("refused: a field input that lists kind", "never kind" in people_with(
    b'field = Field(values=["name", "title"', b'field = Field(values=["kind", "title"'))

# ── Slice B · Connection and keys ──────────────────────────────────────────────────────────────────────────────────────────

connection = part(feed, "connections/example-feed.json")
check("Connection: its body fits broker.v1", not schema_check("broker.v1/broker.schema.json", "#/$defs/connection", connection))
check("Connection: Base's interval and events stay out of the broker's closed body", "interval" not in connection and "events" not in connection)
check("Key: a Type made from outside compiles to Kind/2 key", kind["key"] == {"field": "uid", "prefix": "item:"}
      and kind["base"]["key_space"] == "group" and item["key"]["space"] == "group", kind.get("key"))
REFUSED_B = [
    ("a key on a field that is not required", [(b'uid = Field(max=64, required=True', b'uid = Field(max=64, required=False')], "required text field"),
    ("a key naming no field", [(b'key = "uid"', b'key = "nope"')], "required text field"),
    ("a key longer than 200", [(b'uid = Field(max=64,', b'uid = Field(max=199,')], "at most 200"),
    ("a money call", [(b'"money": False', b'"money": True')], "broker.v1 refuses"),
    ("a host with a scheme", [(b'host = "api.example.com"', b'host = "https://api.example.com"')], "broker.v1 refuses"),
    ("a cookie key header", [(b'auth = "service"', b'auth = "service"\n    key_header = "Cookie"')], "broker.v1 refuses"),
    ("a Connection with no interval", [(b"    interval = 3600\n    events", b"    events")], "expected interval"),
    ("events with no hook", [(b'    hook = {"path"', b'    nohook = {"path"')], "a Connection holds"),
    ("an unknown Connection line", [(b'auth = "service"', b'auth = "service"\n    secret = "x"')], "a Connection holds"),
]
for name, changes, why in REFUSED_B:
    message = refused_feed(*changes)
    check("refused: " + name, why in message, message or "compiled")


# ── Slice C · Automations ──────────────────────────────────────────────────────────────────────────────────────────────────

arrives, reconcile = part(feed, "automations/item-arrives.json"), part(feed, "automations/reconcile.json")
identity = part(feed, "identity.json")
check("Automation: one identity for the package, at the package's own anchor, listing every automation",
      arrives["run_as"] == reconcile["run_as"] == "@identity:automations:feed"
      and identity == {"kind": "Identity", "name": "Feed automations", "automation": "@seed:automations:feed",
                       "shared": ["@seed:automation:feed/item-arrives", "@seed:automation:feed/reconcile"]}
      and part(feed, "identity.json.seed.json")["key"] == "automation-identity:@seed:automations:feed", identity)
SWAPPED = SOURCES("feed")["package.py"]
first, second = SWAPPED.index(b"class ItemArrives(Automation):"), SWAPPED.index(b"class Reconcile(Automation):")
end = SWAPPED.index(b"# \xe2\x94\x80\xe2\x94\x80 Tools")
SWAPPED = SWAPPED[:first] + SWAPPED[second:end].rstrip() + b"\n\n\n" + SWAPPED[first:second] + SWAPPED[end:]
swapped = compile_package(lambda f: dict(SOURCES(f), **{"package.py": SWAPPED}) if f == "feed" else SOURCES(f), "feed")
check("Automation: reordering the automations changes neither the identity nor run_as",
      SWAPPED != SOURCES("feed")["package.py"] and swapped["identity.json"] == feed["identity.json"]
      and swapped["identity.json.seed.json"] == feed["identity.json.seed.json"]
      and part(swapped, "automations/reconcile.json")["run_as"] == reconcile["run_as"])
check("Automation: class names compile to what they stand for", arrives["scope"] == "@seed:collection:feed/inbox"
      and reconcile["steps"][0]["connection"] == "example-feed" and reconcile["steps"][0]["mapping"] == "@seed:mapping:feed/feed-items")
check("Automation: a create of a keyed Type is made at its key in a group's key space", arrives["steps"][0]["key"] == {
    "key": {"copy": "fact.body.id"}, "space": "@seed:operator:group", "prefix": "item"})
check("Collection: the package's own, in its folder, which only its automations' identity may change",
      part(feed, "collections/inbox.json") == {"kind": "Collection", "name": "Inbox", "shape": "Collection/1"}
      and part(feed, "collections/inbox.json.seed.json") == {"key": "collection:feed/inbox", "order": 27,
                                                             "change": ["@identity:automations:feed"], "see": []})
check("Connection: filed in the scope of the automations it sets off and, run on the broker's own key, where the broker reads it",
      part(feed, "connections/example-feed.json.seed.json")["in"] == ["@seed:collection:feed/inbox", "@seed:operator:connections"])
check("a request on the broker's own key: the broker sees the automation and the mapping that ask for it, and no other automation",
      [part(feed, f + ".seed.json")["see"] for f in ("automations/reconcile.json", "mappings/feed-items.json", "automations/item-arrives.json")]
      == [["@broker"]] * 2 + [[]])
check("Connection: seen by no one else (the events the broker takes are facts on it: customers' meetings, 11 Dec 2026)",
      part(feed, "connections/example-feed.json.seed.json")["see"] == [])
check("Connection: one with a hook gives the broker change on it, the right the core asks to add a fact (its kept events); "
      "one with none gives only the operator's group", part(feed, "connections/example-feed.json.seed.json")["change"]
      == (["@seed:operator:group", "@broker"] if isinstance(connection.get("hook"), dict) else ["@seed:operator:group"]))
check("Mapping: compiled to mapping.v1", part(feed, "mappings/feed-items.json")["node"] == {
    "in": "@seed:collection:feed/inbox", "kind": "Item", "match": "uid"})
manifest = part(feed, "release.json")
check("Automation: the expected intervals are in the release, never in the body", manifest["expects"] == [
    {"what": "connection", "name": "example-feed", "every": 3600, "tier": DEFAULT_TIER},
    {"what": "automation", "name": "an event from the feed becomes its Item", "every": 3600},
    {"what": "automation", "name": "the feed's own list read again, so a missed event is corrected", "every": 3600}]
      and "interval" not in arrives and "expect" not in arrives)

KEY = b'key={"key": copy(fact.body.id), "space": seed("operator:group"), "prefix": "item"}'
STEPS = (b'steps = [do.create(in_=Inbox, ' + KEY + b',\n'
         b'                       body={"kind": "Item", "uid": copy(fact.body.id), "name": copy(fact.body.title), "stage": "draft"})]')
AUTO = b"""    interval = 3600


class Reconcile(Automation):"""
REFUSED_C = [
    ("an automation with no interval", [(AUTO, b"""


class Reconcile(Automation):""")], "expected interval"),
    ("a kept event kind no automation maps", [(b'["item.created", "item.changed"])]', b'["item.created"])]')], "item.changed"),
    ("an automation the core refuses", [(b'trigger = fact_on(kind="Connection", fact_kind="hook")', b'trigger = fact_on(kind="Connection")')], "the core refuses"),
    ("a tally beside another write", [(b'"stage": "draft"})]', b'"stage": "draft"}), do.tally(on="record", table=seed("rates"), inputs={"n": copy(fact.body.id)}, start=copy(fact.body.id), end=copy(fact.body.id))]'),
                                       (b"fact_on, every, Package", b"fact_on, every, seed, Package")], "tally with another write"),
    ("a write_fact that names no event", [(STEPS, b'steps = [do.write_fact(on="record", body={"kind": "seen"})]')], "name the event it records"),
    ("a create with a new key each run", [(KEY, b'key={"new": "uuid"}')], "new id"),
    ("a keyed Type made at a bare key", [(KEY, b"key=copy(fact.body.id)")], "at its key in a group's key space"),
    ("a keyed Type made under another prefix", [(b'"prefix": "item"}', b'"prefix": "thing"}')], "made at item:<uid>"),
    ("a keyed Type made in the trigger record's space", [(b'seed("operator:group")', b'"record"')], "made at item:<uid>"),
    ("a keyed Type made at a key other than its key field", [(b'{"key": copy(fact.body.id)', b'{"key": copy(fact.body.title)')], "made at item:<uid>"),
    ("a schedule that acts on its slot", [(b'steps = [do.request(connection=Feed, call="items.list", as_="self", mapping=FeedItems)]',
                                           b'steps = [do.set_field(on=seed("x"), field="seen", value="1")]'),
                                          (b"fact_on, every, Package", b"fact_on, every, seed, Package")], "acts on its slot"),
    ("a link step of 110", [(b'"stage": "draft"})]', b'"stage": "draft"}), do.request(connection=Feed, call="items.list", as_="self"), do.link(src="record", dst=Inbox, kind=110)]')], "never 110"),
    ("a name that stands for nothing", [(b"scope = Inbox\n    trigger = every", b"scope = Nothing\n    trigger = every")], "names no"),
    ("a Mapping the core refuses", [(b'match": "uid"}', b'match": "uid", "where": "x"}')], "the core refuses this mapping"),
]
for name, changes, why in REFUSED_C:
    pass
ALLOWED_C = [
    ("a keyed create then a link: both write nothing new when run again", [(b'"stage": "draft"})]', b'"stage": "draft"}), do.link(src="record", dst=Inbox, kind=About)]'),
                                                                     (b"from base import Named,", b"from base import About, Named,")]),
    ("a write_fact naming its event", [(STEPS, b'steps = [do.write_fact(on="record", body={"kind": "seen", "event_id": copy(fact.event_id)})]')]),
]
for name, changes in ALLOWED_C:
    message = refused_feed(*changes)
    check("allowed: " + name, not message, message)
for name, changes, why in REFUSED_C:
    message = refused_feed(*changes)
    check("refused: " + name, bool(message) and why in message, message or "compiled")


from pkg.words.tool_record import refused_calls
check("Tool: an edit that replaces a whole body is refused; set, unset or patch only",
      refused_calls([{"op": "edit", "id": {"$open": "id"}, "rev": {"$open": "rev"}, "body": {}}], set())
      == ["step 0: an edit that replaces the whole body; send set, unset or patch"]
      and not refused_calls([{"op": "edit", "id": {"$open": "id"}, "rev": {"$open": "rev"}, "unset": ["x"]}], set()))


# ── In force: the release on the stand-in brain ──────────────────────────────────────────────────────────────────────────

IDENTITY = "automation-identity:@seed:automations:feed"
brain = brain_with("base", "shell")
new = changed(put(brain, SOURCES, "feed"))
check("In force: Feed brings its Type, Kind, Setup, Collection, Connection, Mapping, automations, identity and tools, all new",
      {"type:Item", "kind:Item", "setup:feed/1.0.0", "collection:feed/inbox", "connection:example-feed", "mapping:feed/feed-items",
       "automation:feed/item-arrives", "automation:feed/reconcile", "release:Feed@1.0.0", "installed:feed", IDENTITY, "tool:feed/add_part",
       "tool:feed/pull_review"} <= set(new) and set(new.values()) == {"new"} and manifest["held"] == [], new)
identity_id = brain.id_of("@identity:automations:feed")
check("In force: run_as is the package's identity, written at its key",
      brain.read("automation:feed/item-arrives")["run_as"] == identity_id
      and json.loads(brain.records[identity_id]["body"])["automation"] == brain.sid("automations:feed"))
check("In force: every automation, as written, passes the core's checker", all(
    core.check_automation(brain.read(key)) is None for key in new if key.startswith("automation:")))
order = list(records(SOURCES, "feed"))
check("Order: the identity, then its Collection, then the Connection filed there; the setup before the Kind filed in it",
      order.index(IDENTITY) < order.index("collection:feed/inbox") < order.index("connection:example-feed")
      and order.index("setup:feed/1.0.0") < order.index("kind:Item"), order)
check("In force: the identity may change its Collection; the Connection is filed in it; the Kind and the automations in the setup",
      {(identity_id, brain.sid("collection:feed/inbox"), "change"), (brain.sid("connection:example-feed"), brain.sid("collection:feed/inbox"), "in")}
      | {(brain.sid(key), brain.sid("setup:feed/1.0.0"), "in") for key in ("kind:Item", "automation:feed/item-arrives", "automation:feed/reconcile")}
      <= brain.links)
check("In force: the setup has its numeric version", brain.read("setup:feed/1.0.0")["version"] == 10000, brain.read("setup:feed/1.0.0"))
check("In force: the Installed record carries the expected intervals", brain.read("installed:feed")["expects"] == manifest["expects"])
check("In force: a second install changes nothing", not changed(look(brain, SOURCES, "feed")[1]))

sys.exit(1 if failures else 0)
