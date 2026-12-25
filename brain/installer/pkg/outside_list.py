"""pkg.outside_list · the hashes in the broker's pin file, taken from the packages.

The broker runs a service Connection's call only when the call, the automation that asks for it and that automation's mapping are
byte for byte the reviewed ones: connection_pins.v1.json holds the sha256 of each (broker/vexa_broker/calls/service.py).
The packages are where they are written. This compiles the packages, works out each record's id and body as the install writes them,
and compares. The broker, its image and shared/deploy/run read only the committed pin file; none of them runs this.

    python3 -m pkg.outside_list                 exit 1 naming every pin that is not what the packages declare
    python3 -m pkg.outside_list --write         refresh the hashes of what is already pinned; the diff is what a reviewer reads
    python3 -m pkg.outside_list --show <name>   what the packages declare for one Connection, as a pin holds it: to add a call or caller by hand

--write changes hashes only. Who may use a key is a reviewer's decision, so it never adds or removes a call or a caller. Where the
host, the key header, the identity a caller runs as, or the calls and callers themselves differ from the packages, that Connection
is named and left as it is; the others are refreshed.

The pin file is the one VEXA_CONNECTIONS_PINS_FILE names, else the one the broker's image ships. Its `installer` is the identity that installs the packages: a record's id is computed from it and the record's key.
A Connection listed in broker/tests/declarations_unpackaged.json has no package on this branch yet, so its callers are not checked.
"""
import hashlib
import json
import os
import re
import sys

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "pkg"

from .release import compile_package, ids
from .read import folders, from_disk
from .corepath import packages_root

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))     # brain/: broker/ stands beside it
PINS = os.path.join("..", "broker", "vexa_broker", "outside", "connection_pins.v1.json")
NOBODY = "00000000-0000-0000-0000-000000000000"      # a list that pins no caller needs no installer
UNPACKAGED = os.path.join("..", "broker", "tests", "declarations_unpackaged.json")


def digest(body):
    """the sha256 a pin holds of a body: the broker's own rule (service_key.digest); broker/tests recomputes the same pins with that one"""
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def requests(body):
    """every (connection, call, mapping) an automation's request steps name"""
    if isinstance(body, dict):
        if body.get("action") == "request":
            yield body.get("connection"), body.get("call"), body.get("mapping")
        for value in body.values():
            yield from requests(value)
    elif isinstance(body, list):
        for value in body:
            yield from requests(value)


def declared(root, installer):
    """({Connection name: body}, {record id: body}) of the packages in root that declare a Connection or make a request, as the
    install writes them, a request that comes through another package's StepTemplate (do.use) included. Only those are compiled: the
    rest have nothing a pin holds, and a whole compile takes minutes"""
    read, kept = from_disk(root), {}

    def sources(name):                                     # a compile asks for every package's files many times
        if name not in kept:
            kept[name] = read(name)
        return kept[name]
    sources.names = read.names
    connections, records = {}, {}

    def own(key):                                          # the id at a key in the installer's names
        return ids.key_id(installer, key)
    for name in folders(root):
        if not any(b"Connection)" in src or b"do.request(" in src or b"do.use(" in src
                   for path, src in sources(name).items() if path.endswith(".py")):
            continue
        parts = compile_package(sources, name)
        for path, content in parts.items():
            if path.endswith(".seed.json") or path + ".seed.json" not in parts or not path.endswith(".json"):
                continue
            text = content.decode() if isinstance(content, bytes) else content
            body = json.loads(ids.with_ids(text, own))
            if not isinstance(body, dict):
                continue
            if body.get("kind") == "Connection":
                connections[body["name"]] = body
            seed = json.loads(parts[path + ".seed.json"])
            records[ids.space_key_id(own(seed["space"]), seed["key"]) if seed.get("space") else own(seed["key"])] = body
    return connections, records


def compare(pins, connections, records, unpackaged):
    """([(Connection, why a person must act)], [(Connection, where, pinned value, declared value)] that --write refreshes)"""
    wrong, stale = [], []
    for name, pin in sorted(pins.items()):
        one_wrong, one_stale = compare_one(name, pin, connections, records, unpackaged)
        wrong += [(name, why) for why in one_wrong]
        stale += [(name,) + line for line in one_stale]
    return wrong, stale


def compare_one(name, pin, connections, records, unpackaged):
    """compare, for one Connection's pin"""
    wrong, stale = [], []

    def same(where, pinned, now):
        if pinned != now:
            stale.append((where, pinned, now))

    service, body = pin.get("service"), connections.get(name)
    if name in unpackaged or (service is None and "hook" not in pin):
        return wrong, stale
    if body is None:
        if service is not None:
            wrong.append("%s: no package declares this Connection" % name)
        return wrong, stale                            # a hook-only pin of a seed outside the packages: broker/tests reads it
    for field in ("host", "key_header"):
        if body.get(field) != pin[field]:
            wrong.append("%s: the package's %s is not the pinned one" % (name, field))
    if "hook" in pin:
        if "hook" not in body:
            wrong.append("%s: its hook is pinned and no longer declared" % name)
        else:
            same(name + " hook", pin["hook"], digest(body["hook"]))
    if service is None:
        return wrong, stale
    for call, pinned in service["calls"].items():
        if call not in (body.get("calls") or {}):
            wrong.append("%s: call %s is pinned and no longer declared" % (name, call))
        else:
            same("%s call %s" % (name, call), pinned, digest(body["calls"][call]))
    used = set()
    for automation, caller in service["callers"].items():
        where = "%s caller %s" % (name, automation)
        asked = records.get(automation)
        if asked is None:
            wrong.append(where + ": no package declares this automation")
            continue
        mine = [(call, mapping) for connection, call, mapping in requests(asked) if connection == name]
        mappings = {mapping for _, mapping in mine}
        if len(mappings) != 1 or not mappings <= set(records):
            wrong.append(where + ": it does not read this Connection through exactly one declared mapping")
            continue
        used |= {call for call, _ in mine}
        if asked.get("run_as") != caller.get("run_as", service["run_as"]):
            wrong.append(where + ": it runs as another identity than the pinned one")
        mapping = mappings.pop()
        same(where, caller["sha256"], digest(asked))
        same(where + " mapping", caller["mapping"], mapping)
        same(where + " mapping body", caller["mapping_sha256"], digest(records[mapping]))
    for call in sorted(set(service["calls"]) - used):
        wrong.append("%s: call %s is pinned and no pinned caller asks for it" % (name, call))
    return wrong, stale


def refreshed(text, stale):
    """the pin file's text with each stale value replaced where it stands, inside its own Connection's pin only, so the diff is the
    hashes and nothing else"""
    by_connection = {}
    for name, where, pinned, now in stale:
        new = by_connection.setdefault(name, {})
        if new.setdefault(pinned, now) != now:
            raise ValueError("%s: one pinned value stands for two records; set it by hand" % where)
    for name, new in by_connection.items():
        start = text.index("{", text.index('"%s": {' % name, text.index('"connections": {')))
        end = start + json.JSONDecoder().raw_decode(text[start:])[1]
        pin = re.sub(r'"([^"]*)"', lambda m: '"%s"' % new.get(m.group(1), m.group(1)), text[start:end])
        text = text[:start] + pin + text[end:]
    return text


def show(name, connections, records):
    """one Connection as the packages declare it, in a service pin's words"""
    body, callers = connections[name], {}
    for record_id, asked in records.items():
        if asked.get("kind") != "Automation":
            continue
        mappings = {mapping for connection, _, mapping in requests(asked) if connection == name}
        if len(mappings) == 1 and mappings <= set(records):
            mapping = mappings.pop()
            callers[record_id] = {"name": asked.get("name"), "run_as": asked.get("run_as"), "sha256": digest(asked), "mapping": mapping,
                                  "mapping_sha256": digest(records[mapping])}
    return {"host": body["host"], "key_header": body.get("key_header"), "calls": {c: digest(d) for c, d in body.get("calls", {}).items()},
            "callers": callers}


def main(argv, repo=REPO, out=print, packages=None):
    path = os.environ.get("VEXA_CONNECTIONS_PINS_FILE") or os.path.join(repo, PINS)      # the file the broker reads
    with open(path, encoding="utf-8") as f:
        text = f.read()
    file = json.loads(text)
    unpackaged = set()
    if os.path.exists(os.path.join(repo, UNPACKAGED)):
        with open(os.path.join(repo, UNPACKAGED), encoding="utf-8") as f:
            unpackaged = set(json.load(f)["connections"])
    if not file.get("installer") and any("service" in pin for pin in file["connections"].values()):
        out("pins: the file pins callers and names no `installer`, so their ids cannot be worked out")
        return 1
    connections, records = declared(packages or packages_root(), file.get("installer") or NOBODY)
    if len(argv) == 2 and argv[0] == "--show":
        if argv[1] not in connections:
            out("pins: no package declares " + argv[1])
            return 1
        out(json.dumps(show(argv[1], connections, records), indent=1, ensure_ascii=False))
        return 0
    if argv not in ([], ["--write"]):
        out(__doc__)
        return 2
    wrong, stale = compare(file["connections"], connections, records, unpackaged)
    for _, why in wrong:
        out("pins: " + why)
    if argv:
        held = {name for name, _ in wrong}
        settled = [line for line in stale if line[0] not in held]
        with open(path, "w", encoding="utf-8") as f:
            f.write(refreshed(text, settled))
        out("pins: %d value%s refreshed" % (len(settled), "" if len(settled) == 1 else "s"))
        stale = [line for line in stale if line[0] in held]
    for _, where, pinned, now in stale:
        out("pins: %s is %s in the packages, pinned as %s" % (where, now, pinned))
    return 1 if wrong or stale else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
