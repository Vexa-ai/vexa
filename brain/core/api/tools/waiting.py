"""What waits for the caller: first what the core knows itself, then what each Package described as data. The core knows no Kind of a Package."""

import json

from core.api.connections.list import connections
from core.api.nodes import in_force, offered, settings, whoami
from core.api.nodes.find import find
from core.api.nodes.form import read_lines
from core.api.request.fault import say_fault
from core.api.request.outside import this_moment
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.steps.inputs import searched
from core.api.tools.session import at_a_job

MOST = 20           # lines of one part, when its Package says no number: what one looks over at a glance. `more` says that there are others
NAMES = ("title", "name")


def waiting_for(caller):
    """* What waits for the caller. A part that could not be read says so, and does not hold up the others."""
    me = whoami.who_am_i(caller)
    parts = [("failed", "Automations that failed", _failed), ("invited", "Invitations", _invited), ("stopped", "Connections that stopped", _stopped),
             ("going", "Groups that will be gone", _going)]
    if caller.session or not _in_person(caller): parts = [part for part in parts if part[0] not in ("invited", "going")]
    if at_a_job(caller): parts = [part for part in parts if part[0] != "stopped"]           # what of its person's works no more, it would tell to all in the Group of the job
    found = [_part(name, title, lambda read=read: read(caller, me)) for name, title, read in parts]
    try:
        described = sorted((key, said) for key, said in in_force.declared().items() if key.startswith("waiting:"))
    except Refusal as no:
        say_fault("waiting", no, None)
        return found + [{"name": "packages", "title": "What Packages say", "more": False, "unread": True}]
    return found + [_part(key.removeprefix("waiting:"), _title(key, said), lambda said=said: _described(caller, me, said)) for key, said in described]


def _in_person(caller) -> bool:
    """Whether the person is there themselves: nobody else says yes to an invitation or hears which Groups go."""
    with as_caller(caller) as base: return base.execute("SELECT core_in_person()")[0][0]


def _title(key, said):
    """A declaration that is not whole costs its own part and no other: without a title it goes by its name."""
    title = said.get("title") if isinstance(said, dict) else None
    return title if isinstance(title, str) else key.removeprefix("waiting:")


def _part(name, title, read):
    """read() -> (lines, are there more). Whatever goes wrong in one part stays in it, and is never taken for «nothing waits»."""
    try:
        nodes, more = read()
    except Exception as error:
        say_fault("waiting:%s" % name, error, None)
        return {"name": name, "title": title, "more": False, "unread": True}
    return {"name": name, "title": title, "nodes": nodes, "more": more}


# ---- what the core knows itself

def _failed(caller, me):
    """Automations whose last run failed, as far as I keep the Group they work for: the database says which."""
    with as_caller(caller) as base:
        runs = base.execute("SELECT automation, ended AS at FROM core_what_stopped() WHERE state = 'failed' LIMIT %s", (MOST + 1,))
        return _lines(base, {run.automation: run.at for run in runs})


def _invited(caller, me):
    """Somebody asks me into a Group, or asks to be let into one that I keep. What waits for me I do not see yet, so its line is made of what the
    database says of it."""
    mine = offered.waiting(caller)["waiting"]
    waits = {}
    with as_caller(caller) as base:
        for group in (group["id"] for group in me["groups"] if group["keeper"]):
            for asks in base.execute("SELECT account, until FROM core_who_asks_in(%s)", (group,)):
                waits[asks.account] = asks.until
        lines, more = _lines(base, waits)
    mine = [{"id": one["node"], "kind": one["kind"], "title": one.get("title") or "", "at": one["at"]} for one in mine]
    return (mine + lines)[:MOST], more or len(mine) + len(lines) > MOST


def _stopped(caller, me):
    """My Connections that do not work, with a reason."""
    stopped = [{"id": one["id"], "kind": "Connection", "title": one["title"], "at": one["last_worked"]} for one in connections(caller) if one["why"]]
    return stopped[:MOST], len(stopped) > MOST


def _going(caller, me):
    """Groups I am in that go with somebody who asked to be erased, and the day: whoever still needs something of it copies it before."""
    with as_caller(caller) as base: groups = base.execute('SELECT "group"::text AS id, name, due FROM core_groups_going()')
    return [{"id": one.id, "kind": "Group", "title": one.name or "", "at": one.due.isoformat()} for one in groups][:MOST], len(groups) > MOST


def _lines(base, when):
    """A line for each of these Nodes, the newest first. when: {id: a time, or None}"""
    newest = sorted(when, key=lambda id: when[id].timestamp() if when[id] else 0, reverse=True)[:MOST]
    seen = read_lines(base, newest, {"body": {"fields": list(NAMES)}})
    lines = [_line(id, seen[id].kind, json.loads(seen[id].body), when[id] and when[id].isoformat()) for id in newest if id in seen]
    return lines, len(when) > MOST


def _line(id, kind, body, at, show=NAMES):
    """title: the fields that the Package wants shown; without a word of it, the title of the Node or else its name."""
    said = [str(body[field]) for field in show if body.get(field) not in (None, "")]
    return {"id": id, "kind": kind, "title": " · ".join(said[:1] if show == NAMES else said), "at": at}


# ---- what a Package described

def _described(caller, me, said):
    """{title, kind, where, show, most}: what `find` finds by it, as the caller. In `where`, `trigger.person` is the person and `inputs.groups` their Groups."""
    so_far = {"trigger": {"person": caller.person}, "inputs": {"groups": [group["id"] for group in me["groups"]]}, "now": this_moment(),
              "settings": settings.values_for(caller)}
    show = said.get("show") or NAMES
    show = (show,) if isinstance(show, str) else tuple(show)
    page = find(caller, kind=said["kind"], where=searched(said["where"], so_far), fields=list(show), most=said.get("most", MOST))
    return [_line(node["id"], node["kind"], node["body"], node["at"], show) for node in page["nodes"]], "next" in page or "unread" in page
