"""What begins by the clock?

A start is one number, the slot, the same whoever asks. A slot is queued once. When the Brain was off, the newest one it missed runs late, and older
ones are not made up.
"""

import datetime

from core.api.language.trigger import schedule_of, with_its_time
from core.api.nodes import settings
from core.api.request import fault, pool, time_limit
from core.api.request.forms import THE_WORKER
from core.api.request.outside import this_moment
from core.api.request.transaction import as_caller
from core.api.runs import many_nodes, queue
from core.api.runs.load import automations
from core.api.runs.loops import new_chain
from core.api.runs.outcome import is_busy
from core.api.runs.places import place_of, save_place

LOOK_AGAIN = 30.0       # seconds until a busy database is asked again, or whether one that failed runs once more. The shortest clock is a minute
NEXT = {}               # Automation -> (its version and how often it comes, when it was looked at, when it is again), so the database is not asked each second


def due_now():
    """Queues all that is due. One Automation that cannot be looked at now holds up no other: it is looked at again a little later."""
    in_force, at = automations(), this_moment()
    for id in NEXT.keys() - {automation.id for automation in in_force}: del NEXT[id]
    for automation in in_force:
        number = next((number for number, trigger in enumerate(automation.triggers) if "on" not in trigger), None)      # a list has one clock at the most
        if number is None: continue
        limits = settings.values(automation.group, fresh=True)
        trigger = with_its_time(automation.triggers[number], limits)        # a Setting may say how often
        as_seen, (seen, looked, when) = (automation.rev, trigger.get("every")), NEXT.get(automation.id, (None, None, None))
        if seen == as_seen and looked <= at < when: continue            # a clock that was moved back since says nothing of when
        time_limit.begin()
        try:
            with pool.keep_connection(): when = _start(automation, number, trigger, limits, at)     # each Node of a share is asked for by itself, in some small writes
        except Exception as error:
            fault.say_fault("clock", error, None)
            when = _soon(at)
        NEXT[automation.id] = (as_seen, at, when)


def _start(automation, number, trigger, limits, at):
    """Queues what this clock calls for -> when to look again. trigger: the clock; number: which of its triggers that is."""
    form = {key: trigger[key] for key in ("every", "daily", "zone", "days") if key in trigger}
    with as_caller(THE_WORKER) as base: [(since, last)] = base.execute("SELECT since, slot FROM core_due(%s, %s)", (automation.id, form))
    # A new `every` begins with the time it is in; a new `daily` whose hour has passed today waits for its next day.
    due = schedule_of(trigger, at, since if "daily" in trigger else None)
    # A last one that is still to come was queued by a clock that was ahead and is put right since: it counts for nothing. A slot that had its run gets no second one (core_queue_run).
    is_new = due["slot"] is not None and (last is None or due["slot"] > last or last > due["slot"] + 1)

    if due["for_each"]:
        _for_each(automation, number, due, limits, at, is_new)
        return due["next"]
    if is_new: _queue(automation, number, "clock/%d" % due["slot"], due["slot"])
    elif due["retry"] and due["slot"] is not None: _again(automation, number, due, at)
    return min(due["next"], _soon(at)) if due["retry"] else due["next"]


def _again(automation, number, due, at):
    """The last run did not go: so many seconds after it the same start runs once more. One that was refused counts too, for a service refuses for a time."""
    with as_caller(THE_WORKER) as base: rows = base.execute("SELECT state, ended FROM core_last_runs(%s, 1)", (automation.id,))
    if not rows or rows[0].state not in ("failed", "refused") or at < rows[0].ended + datetime.timedelta(seconds=due["retry"]): return
    _queue(automation, number, "clock/%d/again/%d" % (due["slot"], at.timestamp() // due["retry"]), due["slot"])


def _for_each(automation, number, due, limits, at, is_new):
    """One run for each Node of this start's share. The share is written down before the first is queued, so one that was stopped half way is finished."""
    place = place_of(automation.id, "schedule", automation.id) or {"slot": None, "after": None, "left": []}
    if place["left"] and place["rev"] == automation.rev: _queue_share(automation, number, place)      # another version may want other Nodes
    if not is_new or place["slot"] == due["slot"]: return           # this start has its share already

    try: share, after = many_nodes.of_the_clock(automation, due["for_each"], place["after"], at, limits)
    except Exception as error:
        if is_busy(error): raise
        fault.say_fault("clock", error, None)
        why = getattr(error, "why", "fault")                        # it would be no other in half a minute. Its Keepers see it, and the next start tries again
        return _begins_nothing(automation, due["slot"], "failed" if why == "fault" else "refused", why)
    place = {"rev": automation.rev, "slot": due["slot"], "after": after, "left": share}
    _keep(automation, place)
    if share: _queue_share(automation, number, place)
    else: _begins_nothing(automation, due["slot"], "nothing to do", "not_so")


def _queue_share(automation, number, place):
    for node, person in place["left"]: _queue(automation, number, "clock/%d/%s" % (place["slot"], node), place["slot"], node, person)
    _keep(automation, {**place, "left": []})


def _queue(automation, number, cause, slot, node=None, person=None):
    """The chain counts on the Node, when there is one, and not on the Account that all of them share."""
    start = {"rev": automation.rev, "trigger": number, "on": "clock", "slot": slot, "order": node, "depth": 1,
             "chain": new_chain("%s:%s" % (automation.id, cause), node or automation.run_as)}
    if node: start["node"] = node
    if person: start["person"] = person
    queue.begin_run(automation, cause, node, start, node or automation.run_as)


def _begins_nothing(automation, slot, state, why): queue.queue_run(automation.id, "clock/%d" % slot, None, {"slot": slot}, {"state": state, "why": why})


def _keep(automation, place): save_place(automation.id, "schedule", automation.id, None, place)


def _soon(at): return at + datetime.timedelta(seconds=LOOK_AGAIN)
