"""What begins because something changed?

The Worker reads the news in stretches, from the place it kept. Each Account that Automations act as reads the stretch for itself, so what starts an
Automation is what its own Account may see; and what goes by a Grant, by the Grant of each person on whose own something changed. The
place is kept only when all that the stretch starts is queued. So a process that stops half way reads it once more, and no run is queued twice.

One Group must not fill the queue for all. When it has too many runs waiting, the place up to which its own were queued is kept beside, and all others go
on. It is read from there when some of its runs are done, so nothing it calls for is lost. It is only late.
"""

from core.api.nodes import link_kinds
from core.api.nodes.read import get_nodes
from core.api.request import time_limit
from core.api.request.forms import ALL, THE_WORKER, WORKER
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.runs.load import automations, put_aside
from core.api.runs.places import newest_change, place_of, places_behind, save_place
from core.api.runs.queue import begin_run
from core.api.runs.started_by import WRITTEN_AS, Change, started_by
from core.api.runs.tell import tell_failed
from core.api.steps.inputs import HEAD

STRETCH = 1000                  # changes in one stretch, so that what is read and not yet queued stays small
CATCH_UP = 100                  # the same for one that is behind: it is mostly refused again after a few, and is asked at every turn


def read_on():
    """Deals with the next stretch. True: there is more. While the database is busy it breaks off here and is done again: no change is passed by."""
    time_limit.begin()
    place = place_of(WORKER, "changes")
    with as_caller(THE_WORKER) as base: newest, behind = newest_change(base), places_behind(base)
    after = place["pos"] if place else newest               # the first time: from now on
    more = [share for share in list(behind) if _catch_up(share, after, behind)]

    upto = min(newest, after + STRETCH)
    if upto > after: _queue_all(after, upto, behind, lambda share: share not in behind)
    if place is None or upto > after: save_place(WORKER, "changes", None, None, {"pos": upto})      # last: whoever fell behind has a place of its own by now
    return bool(more) or upto < newest


def _catch_up(share, upto, behind):
    """The next stretch of one that is behind, up to where all others are. True: it can go on at once."""
    after = behind.pop(share)
    end = min(after + CATCH_UP, upto)
    _queue_all(after, end, behind, lambda one: one == share and share not in behind)
    if share in behind: return False                        # refused again
    save_place(WORKER, "changes", share, None, {"pos": end} if end < upto else None)
    if end < upto: behind[share] = end
    return end < upto


def _queue_all(after, upto, behind, is_meant):
    """is_meant(share): whether what begins on this one's account is queued now."""
    for change, listening in _news(after, upto, is_meant):
        for automation in listening: _start(change, automation, behind, is_meant)


def _news(after, upto, is_meant):
    """[(a change, the Automations whose Account sees it)], in the order of the changes: what came first starts first, whoever saw it."""
    readers, by_grant, news = {}, {}, []                                  # the Automations are read after `newest`, so none that this stretch brought is missed
    for automation in automations():
        if automation.group != ALL and not is_meant(automation.group): continue
        for goes_by, listens in ((readers, False), (by_grant, True)):
            if any("on" in trigger and ("grant" in trigger) == listens for trigger in automation.triggers):
                goes_by.setdefault((automation.run_as, automation.group), []).append(automation)
    link_kinds.names(fresh=True)                            # and so are the names of links that it brought
    of_writes = [listening for listening in readers.values() if any(trigger.get("on") in WRITTEN_AS and "grant" not in trigger for one in listening for trigger in one.triggers)]
    nodes = _changed(after, upto) if by_grant or of_writes else []
    for listening in readers.values():
        try:
            news += [(change, listening) for change in _read(listening[0].acting(), after, upto)]
            if listening in of_writes: news += [(change, listening) for change in _writes(listening[0], nodes, after, upto)]
        except Refusal as no:
            if no.status != 401: raise
            for automation in listening: put_aside(automation, "nobody_there")      # its Account has ended. The others go on
    for listening in by_grant.values():
        for by, theirs in _persons(listening[0], nodes): news += [(change, listening) for change in _read(listening[0].acting(by=by), after, upto, theirs)]
    return sorted(news, key=lambda one: one[0].number)


def _changed(after, upto):
    with as_caller(THE_WORKER) as base: return base.execute("SELECT nodes FROM core_changed_nodes(%s, %s, %s)", (after, STRETCH, upto))[0][0] or []


def _writes(automation, nodes, after, upto):
    """That a Node was made, changed or ended is its history, which only those read who may recall it. Without a Grant the Automation does in the one Group where the Node stands, if
    everybody in it may. Else such a write starts nothing. That it does not run there at all its Keepers are told."""
    at, rest = {}, nodes
    while rest:                                             # what did not fit into one answer is asked for again. The first always fits
        read = get_nodes(automation.acting(), rest, HEAD)
        for node in read["nodes"]: at.setdefault(automation.group_of(node), []).append(node["id"])
        rest = read["unread"]
    if at.pop(None, None): put_aside(automation, "groups_apart")
    return [change for group, ids in at.items() for change in _read(automation.acting(group=group), after, upto, ids) if change.source == "core"]


def _persons(automation, nodes):
    """[({person, grant}, those of these Nodes that are their own)]: who let this Automation act for them."""
    with as_caller(THE_WORKER) as base:
        rows = base.execute('SELECT node, "grant"::text AS id, account::text FROM core_grants_for(%s, %s)', (automation.run_as, nodes))
    theirs = {}
    for row in rows: theirs.setdefault((row.account, row.id), []).append(row.node)
    return [({"person": person, "grant": grant}, own) for (person, grant), own in theirs.items()]


def _read(account, after, upto, nodes=None):
    """What this Account sees of the stretch, or of what happened to these Nodes in it."""
    found, more = [], True
    while more:
        time_limit.begin()
        with as_caller(account) as base:
            *lines, last = base.execute("SELECT number, id, node, body, source, by, at, more, lost FROM core_changes(%s, %s::uuid[], %s, %s)", (after, nodes, STRETCH, upto))
        if last.lost: tell_failed("changes_lost")
        found += [Change(*line[:7]) for line in lines]
        after, more = last.number, last.more and last.number < upto        # `more` speaks of all the news there is, also past this stretch
    return found


def _start(change, automation, behind, is_meant):
    """Queues the run this change starts, if it starts one. What cannot be judged, and will not be a minute later either, is a run that did not begin:
    its Keepers see it, and all others go on. It waits on account of its Group; for an Automation of «all», of whoever began the chain."""
    time_limit.begin()
    cause = "event/%d" % change.id
    start = started_by(change, automation)
    if start is None: return
    share = automation.group if automation.group != ALL else start["chain"]["by"]
    if not is_meant(share): return

    try: begin_run(automation, cause, start["order"], {**start, "share": share}, start["chain"]["by"], start.get("not_judged"))
    except Refusal as no:
        if no.more.get("what") != "runs_waiting_group_most": raise
        behind[share] = change.number - 1                   # up to here all of it is queued. This change is read again
        save_place(WORKER, "changes", share, None, {"pos": change.number - 1})
