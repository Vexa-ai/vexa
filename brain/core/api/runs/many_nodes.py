"""Which of many Nodes is it the turn of, when one Automation goes through them?

The clock, with `for_each`, takes a share and keeps the place where the next start goes on; past the last Node it begins again from the first.
"""

import json

from core.api.connections.grant import next_living
from core.api.language.condition import search_for
from core.api.language.target import node_said
from core.api.language.trigger import is_due
from core.api.language.value import paths_of
from core.api.nodes.read import get_nodes
from core.api.request.forms import THE_WORKER
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.runs.claim import for_whom, grant_by
from core.api.runs.load import settings_for
from core.api.runs.started_by import in_scope
from core.api.steps.inputs import node_at

READ_AT_ONCE = 500      # Nodes in one question: half of what get_nodes takes, so that their texts mostly fit into one answer
PAGES = 5               # of them, for one start by the clock. So it ends in time also when hardly any Node fits
PERSONS = 100           # the same where it goes by a Grant, one question for each
FOUND = """SELECT id, place FROM core_find(kind => %s, words => NULL, cond => %s::jsonb, within => %s, right_of => %s, sorted_by => '-new', ended => false,
  after => %s::jsonb, most => %s)"""


def of_the_clock(automation, for_each, after, now, limits):
    """-> ([(Node, the person it is of, or None)], where the next start goes on). The oldest first, and all of it as the Account of the Automation; with a Grant one
    person after another, and by the Grant of each."""
    so_far = {"now": now, "settings": limits}
    condition = search_for(for_each["when"], so_far) if "when" in for_each else True
    if condition is False: return [], None
    condition = None if condition is True else json.dumps(condition)
    if "grant" in for_each: return _of_persons(automation, for_each, condition, after, so_far)

    caller = automation.acting()
    group = node_at(node_said(for_each["within"], so_far), {"caller": caller}) if "within" in for_each else None
    share, most = [], limits["for_each_nodes"]
    for _ in range(PAGES):
        # The place is asked of the database itself: the one that nodes/find.py gives away is good for a day, and a clock may start once a week.
        found, after = _find(caller, for_each, condition, automation.scope if group is None else None, group, after, most - len(share))
        ids = _whose_turn(automation, caller, for_each, so_far, found)
        if group is None and automation.scope is None: ids = [id for id in ids if in_scope(caller, id, automation)]     # the own Collection of each Group
        share += [(id, None) for id in ids]
        if after is None or len(share) >= most: break
    return share, after


def _of_persons(automation, for_each, condition, after, so_far):
    """What is somebody's own, for each whose Grant lives. after: {done: the Grant of the last who had their turn, grant: whose turn it is, place: where it goes on in theirs}"""
    share, most, after = [], so_far["settings"]["for_each_nodes"], after or {}
    for _ in range(PERSONS):
        living = next_living(THE_WORKER, automation.run_as, after.get("done"))
        if living is None: return share, None
        grant, person = living.id, living.account
        by = grant_by(automation, person, for_each["grant"])
        if by is None or by["id"] != grant:             # it is at another Connection
            after = {"done": grant}
            continue
        caller = automation.acting(by={"person": person, "grant": grant})
        with as_caller(caller) as base: [(own,)] = base.execute("SELECT core_group_of_their_own(%s)", (person,))
        found, place = _find(caller, for_each, condition, own, None, after.get("place") if after.get("grant") == grant else None, most - len(share))
        ids = [id for id in _whose_turn(automation, caller, for_each, so_far, found) if for_whom(automation, id, for_each["grant"])]
        share += [(id, person) for id in ids]
        after = {"done": after.get("done"), "grant": grant, "place": place} if place else {"done": grant}
        if len(share) >= most: break
    return share, after


def _find(caller, for_each, condition, within, right_of, after, most):
    """-> (the next ids, where it goes on)."""
    asked = (for_each["kind"], condition, within, right_of, None if after is None else json.dumps(after), min(most, READ_AT_ONCE))
    with as_caller(caller) as base: *found, last = base.execute(FOUND, asked)
    return [row.id for row in found], last.place


def _whose_turn(automation, caller, for_each, so_far, ids):
    """`within` means what a run may change there, not all that is seen. The condition was judged by the search."""
    if "due" not in for_each and "within" not in for_each: return ids
    nodes = _read(caller, ids, for_each)
    if "within" in for_each: nodes = _can_be_changed(automation, nodes, for_each)
    return [node["id"] for node in nodes if _is_its_turn(node, for_each, so_far)]


def _can_be_changed(automation, nodes, for_each):
    """Asked as the run will work: in the one Group where the Node stands, as run.py has it. Without a Group the Automation only looks, and may change nothing:
    so it is nobody's turn where it does not run."""
    groups = {}
    for node in nodes: groups.setdefault(automation.group_of(node), []).append(node["id"])
    may = {node["id"] for group, ids in groups.items() for node in _read(automation.acting(group=group), ids, for_each) if node["may_change"]}
    return [node for node in nodes if node["id"] in may]


def _is_its_turn(node, for_each, so_far):
    the_time = {name: said for name, said in for_each.items() if name != "when"}
    return is_due(the_time, {**so_far, "node": node["id"], "record": node["body"], "settings": settings_for(node["id"], the_time, so_far["settings"])})


def _read(caller, ids, for_each):
    """Of each only the fields that say whether it is its turn. One that has gone meanwhile is left out."""
    due = for_each.get("due")
    fields = {due["field"], *(path.split(".")[1] for path in paths_of(due["lead"]) if path.startswith("record."))} if due else {"kind"}
    got = get_nodes(caller, ids, {"pieces": ["body"], "fields": sorted(fields)}) if ids else {"nodes": [], "unread": []}
    if got["unread"] or any(node.get("left_out") for node in got["nodes"]): raise Refusal(413, "too_big", "the Nodes are too long to be read together")
    return got["nodes"]
