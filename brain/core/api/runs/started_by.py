"""Which Automations does a change start?"""

from typing import Any, NamedTuple

from core.api.language.condition import holds, reads_the_clock
from core.api.language.target import node_said
from core.api.language.value import paths_of
from core.api.nodes import settings
from core.api.nodes.read import get_node, get_text_at
from core.api.nodes.walk import walk
from core.api.request import fault
from core.api.request.forms import WORKER
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.runs.claim import for_whom
from core.api.runs.load import settings_for
from core.api.runs.loops import new_chain
from core.api.runs.outcome import is_busy
from core.api.steps.for_a_person import is_event
from core.api.steps.inputs import HEAD, NOT_THERE, node_at

WRITTEN_AS = {"create": "node.create", "change": "node.edit", "end": "node.end"}      # each `on`, as a Fact of the Brain says it
DEEPEST = 5                         # how many Collections inside each other a scope reaches: as many as `walk` goes


class Change(NamedTuple):
    """One line of core_changes: a Fact, and its place in the order of all."""
    number: int
    id: int
    node: str
    body: Any
    source: str
    by: str
    at: Any


def started_by(change, automation):
    """What its run begins with, or None: this change does not start it. One change gives one run, however many of its triggers it meets.

    With `not_judged` nobody could say whether it does, and why: the run does not begin, and when a Keeper says «again» it is asked once more."""
    body = change.body if isinstance(change.body, dict) else {}
    for number, trigger in enumerate(automation.triggers):
        try:
            if not _is_meant(trigger, change, body, automation): continue
            fits, person = meets(automation, trigger, change.node, body.get("rev"))
        except Exception as error:
            if is_busy(error): raise
            if not isinstance(error, Refusal): fault.say_fault("changes", error, None)
            return {**_begins_with(change, body, automation, number, trigger), "not_judged": getattr(error, "why", "fault")}
        if fits: return {**_begins_with(change, body, automation, number, trigger), **({"person": person} if person else {})}
    return None


def meets(automation, trigger, node, rev):
    """Is it the right Node -> (yes or no, the person it is for when the trigger goes by a Grant). rev: the version that the change made.

    All is read as the Account of the Automation, by that Grant when there is one: what it does not see starts nothing."""
    try:
        grant = for_whom(automation, node, trigger["grant"]) if "grant" in trigger else None
        if "grant" in trigger and grant is None: return False, None
        caller = automation.acting(by=grant and {"person": grant["account"], "grant": grant["id"]})
        found = get_node(caller, node, HEAD)
        if found["kind"] != trigger["kind"]: return False, None
        if "field" in trigger and not _changed_field(caller if grant else automation.acting(group=automation.group_of(found)), node, rev, trigger["field"]): return False, None
        return (True, grant["account"]) if grant else (in_scope(caller, node, automation), None)
    except Refusal as no:
        if no.status not in NOT_THERE: raise
        return False, None


def in_scope(caller, node, automation):
    """It lies in the Collection the Automation works in, or in one inside it. With {"own": Collection}: in the one that somebody has of it."""
    above = _collections_of(caller, node, DEEPEST)
    if automation.scope: return automation.scope in {one["id"] for one in above}
    shared = node_at(node_said(automation.body["scope"]["own"], {}), {"caller": caller})
    with as_caller(caller) as base:
        return any(row.stands_for == shared for row in base.execute("SELECT stands_for FROM core_whose_own(%s::uuid[])", ([one["id"] for one in above],)))


def _collections_of(caller, node, depth):
    """The Collections this Node lies in, so many steps up, as far as the caller sees."""
    found, after = [], None
    while True:
        page = walk(caller, node, "in", depth, "out", ["kind"], after, 500)
        if page.get("unread"): raise Refusal(413, "too_big", "it lies in more Collections than can be read together")
        found, after = found + page["nodes"], page.get("next")
        if after is None: return found


def text_at(caller, node, rev):
    """The text of a Node at that version, or None: there was none, or this caller may not have it."""
    if rev < 1: return None
    try: return get_text_at(caller, node, rev)["body"]
    except Refusal as no:
        if no.status not in NOT_THERE: raise
        return None


def _is_meant(trigger, change, body, automation):
    """What the change says by itself. Nothing is read for it, so most changes stop here."""
    on = trigger.get("on")
    if on is None or change.source == "worker": return False        # by the clock; or the Worker's own word
    if "grant" in trigger and (change.by == WORKER or (body.get("cause") or {}).get("automation") == automation.id): return False     # what it writes for a person does not start it again
    if on != "fact": return change.source == "core" and body.get("op") == WRITTEN_AS[on]
    if change.source == "core" or body.get("kind") != trigger["fact_kind"]: return False
    if trigger["fact_kind"] == "hook" and not is_event(change.by, change.source, body): return False
    # A Fact is never changed. So a condition that reads nothing else, nor the time, is settled now, and no run waits only to hear no.
    when = automation.body.get("when")
    settled = when is not None and {path.split(".")[0] for path in paths_of(when)} == {"fact"} and not reads_the_clock(when)
    return not settled or holds(when, {"fact": body, "settings": settings_for(change.node, when, settings.values(automation.group, fresh=True))})


def _changed_field(caller, node, rev, field):
    """Did this version change this field. Whoever may not recall both texts is not told, and then it starts nothing."""
    before, after = text_at(caller, node, rev - 1), text_at(caller, node, rev)
    return before is not None and after is not None and before.get(field) != after.get(field)


def _begins_with(change, body, automation, number, trigger):
    """References only. The run reads the rest itself, as its own Account."""
    before, is_from_service = body.get("cause") or {}, is_event(change.by, change.source, body)
    # On one Connection come the events of everybody, and they would wait for each other. So each is an order of its own.
    order = "event:%d" % change.id if is_from_service else change.node
    chain = before.get("chain") or new_chain("event:%d" % change.id, change.node if is_from_service else change.by)
    start = {"rev": automation.rev, "trigger": number, "on": trigger["on"], "node": change.node, "event": change.id, "order": order,
             "depth": before.get("depth", 0) + 1, "chain": chain}
    return {**start, "node_rev": body["rev"]} if trigger["on"] == "change" else start
