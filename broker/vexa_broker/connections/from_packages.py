"""What the Packages ask of an outside service is what the Broker's list lets out. A call that is not in the list, or is there under another sum,
goes nowhere: the calendar of everybody would fall silent. So this is asked before the Packages are sent.

  python -m vexa_broker.connections.from_packages <list> <asked> [<clients>]          0: all of it would go out. 1: each that would not, in words
  python -m vexa_broker.connections.from_packages write <list> <asked> [<clients>]    writes the list anew for these Packages, and says each thing
                                                                                      it changed

<list>: connection_pins.v1, the file that VEXA_CONNECTIONS_PINS_FILE names, or the one in the Broker's image. <asked>: the Packages as they will be sent, all in one file, as
`python3 -m installer.pkg build <folder> .. > <asked>` of the Brain says it. <clients>: oauth_clients.v1, for a Connection where one signs in with a client of ours.

The list says where a person's key may go and what may be done with it. So what `write` changed is read by a person before it goes to customers, and what
belongs to no Connection of these Packages stays as it is."""
from __future__ import annotations

import json
import os
import sys

from .catalog import bare, digest

NO_LIST = {"contract": "connection_pins.v1", "connections": {}}
NO_CLIENTS = {"contract": "oauth_clients.v1", "clients": {}}


# ---- What the Packages ask

def connections(path):
    """-> {name: the Connection as it will stand in the Brain}"""
    with open(path, encoding="utf-8") as opened: nodes = [node["body"] for package in json.load(opened)["packages"] for node in package.get("nodes", ())]
    out = {body["name"]: body for body in nodes if body["kind"] == "Connection"}
    if not out: sys.exit("no Package in %s has a Connection, so nothing could be checked" % path)
    other = sorted(name for name, said in out.items() if said.get("auth") != "person")
    if other: sys.exit("%s opens with no key of a person: its place in the list is written by hand" % ", ".join(other))
    return out


def in_the_list(asked, before):
    """its place in the list. `before`, the one it has now, says what only a person can: which answers are never kept, and that the whole of it is held"""
    calls = asked["calls"]
    passed_on = {name for name, call in calls.items() if call.get("stream") or call.get("answer") == "bytes"} | set(before.get("relay", {})) & set(calls)
    out = {"host": asked["host"], "key_header": asked.get("key_header"), "calls": {name: digest(call) for name, call in calls.items()},
           "provider": asked.get("credential", {}).get("provider"), "hook": digest(asked["hook"]) if "hook" in asked else None,
           "relay": {name: calls[name]["path"] for name in sorted(passed_on)}, "unkept": [name for name in before.get("unkept", []) if name in calls],
           "body": digest(asked) if "body" in before else None}
    return {name: value for name, value in out.items() if value or name == "key_header"}


def of_the_client(asked):
    """-> (which client, what it has to be allowed), or None where one does not sign in with one. Of a path with a {place} the Broker takes what stands before it: all that begins so"""
    said = asked.get("credential", {}).get("oauth2")
    if said: return said["client"], {"authorize": [said["authorize"]], "exchange": [said["token"]], "scopes": said["scopes"], "params": {name: [value] for name, value in said.get("params", {}).items()},
                                     "connections": {asked["name"]: {"scopes": said["scopes"], "paths": sorted({call["path"].split("{")[0] for call in asked["calls"].values()})}}}


# ---- What would not go out

def faults(listed, asked, clients):
    for name, said in asked.items():
        now = listed.get(name)
        if now is None: yield "%s is not in the list: nobody could connect it" % name; continue
        wanted = in_the_list(said, now)
        for what in ("host", "key_header", "provider"):
            if now.get(what) != wanted.get(what): yield "%s: its %s is %s, and the list says %s. Nothing of it would run" % (name, what, wanted.get(what), now.get(what))
        for call, right in wanted["calls"].items():
            if now.get("calls", {}).get(call) != right: yield "%s: the call %s is %s. It would be refused each time" % (name, call, "not in the list" if call not in now.get("calls", {}) else "another than the list has")
        for call, path in wanted.get("relay", {}).items():
            if now.get("relay", {}).get(call) != path: yield "%s: what %s brings, a stream or a file, is not passed on: relay has not %s" % (name, call, path)
        if now.get("hook") != wanted.get("hook") and "hook" in wanted: yield "%s: its hook is another than the list has. What happens there would not be told" % name
        if now.get("body") != wanted.get("body"): yield "%s: the whole of it is another than the list holds" % name
        if clients is not None and of_the_client(said) and not allowed(clients, *of_the_client(said)): yield "%s: the client of its sign-in is not allowed what it asks. Nobody could connect it" % name


def allowed(clients, client, wanted): return clients.get(client) == with_more(clients.get(client, {}), wanted)


def with_more(has, wanted):
    """what a client is allowed, and this too"""
    if isinstance(wanted, list): return has + [one for one in wanted if one not in has] if has else wanted
    if isinstance(wanted, dict): return {**has, **{name: with_more(has.get(name, type(value)()), value) for name, value in wanted.items()}}
    return wanted


# ---- Written anew

def changes(before, after, where=""):
    """each thing that is another now, as `google-calendar/calls/calendar.events: 4ef1.. -> 868f..`"""
    if before == after: return
    if isinstance(before, dict) and isinstance(after, dict):
        for name in sorted({*before, *after}): yield from changes(before.get(name), after.get(name), where + "/" + name if where else name)
    else: yield "%s: %s -> %s" % (where, short(before), short(after))


def short(said):
    said = "nothing" if said is None else said if isinstance(said, str) else json.dumps(said)
    return said[:12] + ".." if len(said) == 64 and " " not in said else said


def read(path, empty):
    if not os.path.exists(path): return empty
    with open(path, encoding="utf-8") as opened: said = json.load(opened)
    if said.get("contract") != empty["contract"]: sys.exit("%s is no %s" % (path, empty["contract"]))
    return bare(said)


def write(path, before, after):
    with open(path, "w", encoding="utf-8") as opened: json.dump(after, opened, indent=1); opened.write("\n")
    for line in changes(before, after): print(line)


def main(args):
    writes = args[:1] == ["write"]
    if len(args) - writes not in (2, 3): sys.exit(__doc__)
    path, packages, *more = args[writes:]
    if not writes and not all(map(os.path.exists, (path, *more))): sys.exit("%s is not there, so nothing could be checked" % " or ".join((path, *more)))
    asked, listed, clients = connections(packages), read(path, NO_LIST), read(more[0], NO_CLIENTS) if more else None
    if not writes:
        wrong = list(faults(listed["connections"], asked, clients and clients["clients"]))
        print("\n".join(wrong + ["For these Packages: the same with `write`, and a look at what it says"]) if wrong else "all that %s ask goes out" % ", ".join(sorted(asked)))
        return 1 if wrong else 0
    write(path, listed, {**listed, "connections": {**listed["connections"], **{name: in_the_list(said, listed["connections"].get(name, {})) for name, said in asked.items()}}})
    if more:
        after = clients["clients"]
        for said in filter(None, map(of_the_client, asked.values())): after = with_more(after, dict([said]))
        write(more[0], clients, {**clients, "clients": after})
    return 0


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
