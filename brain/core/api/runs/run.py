"""How is one run done, from its first Step to its end?"""

import collections
import datetime
import hashlib
import json

from core.api.language import step as steps
from core.api.language.condition import holds
from core.api.language.value import paths_of
from core.api.nodes.read import get_node
from core.api.request import fault, time_limit
from core.api.request.outside import this_moment
from core.api.request.refusal import Refusal
from core.api.runs.claim import may_begin, still_for
from core.api.runs.load import NotNow, settings_for
from core.api.runs.loops import Chain, cause_of
from core.api.runs.outcome import FIRST_WAIT, Ended, finish, how_it_ended, if_failed, is_busy, try_later, were_refused
from core.api.runs.places import place_of, save_place
from core.api.runs.queue import STOPPING, give_back, still_mine, tell
from core.api.runs.started_by import meets, text_at
from core.api.steps.for_a_person import by_their_grant
from core.api.steps.inputs import HEAD, node_at, open_node, so_far_of
from core.api.steps.linked import all_linked
from core.api.steps.one_step import do_step

READ_AGAIN = 2          # how often a Step whose Node somebody changed under its hands is done again at once. Three writers in a row is no chance any more
FACTS_AT_ONCE = 20      # the Fact that began a run is mostly among the newest


class Work:
    """All that the Steps of one run share."""

    def __init__(self, run, automation, limits, so_far, group):
        self.run, self.automation, self.limits, self.so_far, self.group = run, automation, limits, so_far, group
        self.through = {**automation.through, "group": group}
        self.cause = cause_of(run, automation)
        self.chain = Chain(self.cause, limits)
        self.wrote = 0
        self.refused = collections.Counter()        # {why: how many} of the things that were left out while the others went on
        self.acts_for = None                        # {person, grant}, once a Step found them. One whose trigger goes by a Grant finds them anew each time (still_for)
        self.room = limits["linked_at_once"]        # how many Nodes, or things of a list, its Steps may still go through

    def works_for(self, person):
        self.acts_for = self.so_far["trigger"] = person

    def who(self, number, which):
        """Who acts, and for what work, as steps/README.md has it. number: of the Step. which: which of many this time is for, or ""."""
        run, automation = self.run, self.automation
        return {"caller": automation.acting(self.cause, self.group), "gather": None, "work": "/".join([run.id, str(number), which]),
                "through": self.through,
                "need_run": self.need_run, "before_write": self.chain.seen_before(str(number), which),
                "place": lambda source, node: place_of(run.automation, "outside", source, node),
                "save_place": lambda source, node, value: save_place(run.automation, "outside", source, node, value, first=self.need_run)}

    def need_run(self, base):
        """First in each write, and before each question to a service."""
        if not still_mine(self.run)(base): raise Refusal(409, "over", "another Worker has this run now")


def do_run(run):
    """Its Steps, one after the other. Each one that is done is written down, so whoever takes the run next goes on after it."""
    limits = None
    try:
        automation, limits, trigger = may_begin(run)
        work = Work(run, automation, limits, *_what_began_it(run, automation, trigger, limits))
        if run.kept: _go_on_from(work, run.kept)
        elif not _is_wanted(automation, work.so_far): raise Ended("nothing to do", "not_so")
    except (NotNow, Ended, Refusal) as no: return _does_not_begin(run, no, limits)

    for number, step in _steps_of(run, automation):
        if STOPPING.is_set(): return give_back(run)
        try:
            done = _do(work, number, step)
            if done["state"] == "nothing to do": return finish(run, "nothing to do", were_refused(work.refused) or done["why"], number, work.wrote)
            if not reached(run, number, _kept(work, number)): raise Ended("failed", "too_big")
        except (Ended, Refusal) as no: return _stop(work, number, no)
    finish(run, "done", were_refused(work.refused), None, work.wrote)


def reached(run, number, kept):
    """This Step is done, and `kept` is what the next ones need. False: that is too much to keep."""
    return tell(run, lambda base: base.execute("SELECT core_reached(%s, %s, %s, %s)", (run.id, run.lease, number, kept))[0][0])


def _is_wanted(automation, so_far):
    """Whether it may begin is judged by the time it is, however long it waited: no bot is sent to a meeting that is over. Its Steps go by the one clock of the run."""
    return holds(automation.body.get("when"), {**so_far, "now": this_moment()})


# ---- what the Steps may read

def _what_began_it(run, automation, trigger, limits):
    """The queue holds references. What they lead to is read now, as the Account of the Automation, by the Grant of whom it is for, and what it does not see ends the run.
    -> (what the Steps may read, the one Group the run works in)"""
    start = run.input
    so_far = so_far_of(node=start.get("node"), settings=limits, now=run.began)
    if "node" not in start: return so_far, automation.lies_in or automation.group

    so_far["settings"] = settings_for(start["node"], automation.body, limits)
    if start.get("not_judged") and not meets(automation, trigger, start["node"], start.get("node_rev"))[0]: raise Ended("nothing to do", "not_so")
    person = still_for(automation, trigger, start)
    group = automation.group if person else automation.group_of(open_node(automation.acting(), start["node"], HEAD))
    if group is None: raise Ended("refused", "groups_apart")
    caller = automation.acting(cause_of(run, automation), group, by=person)
    node = open_node(caller, start["node"], {"pieces": ["body"]})
    if start["on"] == "clock" and node.get("ended"): raise Refusal(404, "not_found")      # it ended while the run waited: it is none of its Kind now
    so_far.update(rev=node["rev"], record=node["body"])
    if start["on"] == "change": so_far["prev"] = text_at(caller, start["node"], start["node_rev"] - 1)
    elif "event" in start: so_far.update(_fact(caller, start["node"], start["event"], trigger))
    if person: so_far["trigger"] = person
    return so_far, group


def _fact(caller, node, event, trigger):
    """The Fact that began the run. The newest come first, so it is there before an older one, or not at all."""
    wanted, after = {"most": FACTS_AT_ONCE, **({"kinds": [trigger["fact_kind"]]} if "fact_kind" in trigger else {})}, None
    while True:
        got = get_node(caller, node, {"pieces": ["facts"], "facts": {**wanted, **({"after": after} if after else {})}})
        if "facts" not in got: raise Refusal(413, "too_big", "the Facts are too long to be read")
        for fact in got["facts"]:
            if fact["id"] == event: return {"fact": fact["body"], "fact_from": {"id": fact["id"], "source": fact["source"], "by": fact["by"]}}
        after = got.get("next", {}).get("facts")
        if after is None or (got["facts"] and got["facts"][-1]["id"] < event): raise Refusal(404, "not_found")


def _kept(work, number):
    """What only this Worker knows. No Node and no Fact: whoever goes on reads them anew. For whom it works and by which Grant: whether that lives, the
    database asks each time. Of what was answered so far only what a later Step reads, for it may hold the words of a person.
    The one clock of the run, so that the next Worker works out the same, and the chain, so that it knows a ring."""
    (seen, ran), body = work.chain.stands(), work.automation.body
    later = [path.split(".") for path in paths_of([step for _, step in _steps_of(work.run, work.automation, after=number)] + (body.get("on_fail") or []))]
    names = {path[1] if len(path) > 1 else None for path in later if path[0] == "steps"}
    return {"answer": work.so_far["answer"] if any(path[0] == "answer" for path in later) else None,
            "steps": {name: answer for name, answer in work.so_far["steps"].items() if name in names or None in names},
            "made": work.so_far["made"], "for": work.acts_for, "now": work.so_far["now"].isoformat(), "seen": seen, "ran": sorted(ran), "wrote": work.wrote,
            "refused": dict(work.refused), "room": work.room}


def _go_on_from(work, kept):
    work.so_far.update({name: kept[name] for name in ("answer", "steps", "made")}, now=datetime.datetime.fromisoformat(kept["now"]))
    work.chain.back_to((kept["seen"], kept["ran"]))
    work.wrote, work.refused, work.room = kept["wrote"], collections.Counter(kept["refused"]), kept["room"]
    if kept["for"]: work.works_for(kept["for"])


# ---- its Steps

def _steps_of(run, automation, after=None):
    """[(number, Step)] that are still to do: past `after`, or past the last one that was done."""
    after = run.step if after is None else after
    return [one for one in enumerate(automation.body["steps"]) if after is None or one[0] > after]


def _do(work, number, step):
    """One Step, once or for each of many. What it answered is kept for the Steps after it."""
    each = steps.for_each(step, work.so_far)
    done = _once(work, number, step, "", None) if each is None else _for_many(work, number, step, each)
    if step["op"] == "ask_service" and each is None: work.so_far["answer"] = done["answer"]
    if "save_as" in step: work.so_far["steps"][step["save_as"]] = done["answer"]
    if "for" in done: work.works_for(done["for"])
    return done


def _once(work, number, step, which, each):
    """When somebody changed the Node after it was read, nothing was written: it is read again, and may go."""
    for turn in range(READ_AGAIN + 1):
        time_limit.begin()              # each time as long as a request. All of them together end with the lease
        stood = work.chain.stands()
        try: done = do_step(steps.alone(step), {**work.so_far, "each": each}, work.who(number, which))
        except Refusal as no:
            work.chain.back_to(stood)
            if no.why != "changed" or turn == READ_AGAIN: raise
        else: break
    work.wrote += done["wrote"]
    work.refused.update(done.get("refused") or {})
    work.so_far["made"] += done["made"]
    return done


def _for_many(work, number, step, each):
    """One that is refused does not stop the others, and is counted: the run says so at its end. The Step is refused only when all were. A ring, a database that
    is busy, a fault of our own or a run that is no longer ours stops it at once."""
    answers, refused = [], None
    for which, one in _all_of(work, each):
        try: answers.append(_once(work, number, step, which, one)["answer"])
        except Refusal as no:
            if is_busy(no) or no.why in ("fault", "over"): raise
            refused = no
            work.refused[no.why] += 1
    if refused and not answers: raise refused
    return {"state": "done", "why": None, "answer": {"all": answers}}


def _all_of(work, each):
    """-> [(which, what `each` is then)]. More than this run has room for is refused whole: a part that is left out would be missed by nobody."""
    if "items" in each: many = [(name, {"item": item}) for name, item in _named(each["items"])]
    else: many = [(one["id"], one) for one in _linked(work, each["linked"])]
    if len(many) > work.room: raise Refusal(413, "too_big", "this is for %d, and this run may go through %d more" % (len(many), work.room))
    work.room -= len(many)
    return many


def _named(items):
    """[(a name, the thing)] for a list. The name is made of what the thing says, so a run taken up again after the list changed knows each again."""
    seen, out = {}, []
    for item in items:
        name = hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()[:16]
        seen[name] = seen.get(name, 0) + 1
        out.append((name if seen[name] == 1 else "%s-%d" % (name, seen[name]), item))
    return out


def _linked(work, said):
    who = by_their_grant(work.so_far, {"caller": work.automation.acting(work.cause, work.group), "through": work.through})
    return all_linked(who["caller"], node_at(said["node"], who), said, work.so_far)


# ---- its end

def _stop(work, number, no):
    """A Step did not go. The run waits and comes again, or it ends, and then the Automation may say what to do about it."""
    ended = how_it_ended(work.run, no, work.limits)
    if ended is None: return
    state, why, until = ended
    if until: return try_later(work.run, until)
    if why != "ring":           # what a ring sets off would only carry it on
        work.so_far["failure"] = {"status": state, "reason": why, "step": number}
        for at, step in if_failed(work.automation, work.so_far):
            try: _do(work, "on_fail/%d" % at, step)
            except (Ended, Refusal) as also:
                fault.say_fault("run", also, None)
                break                               # the ones after it count on it
    finish(work.run, state, why, number, work.wrote)


def _does_not_begin(run, no, limits):
    """No Step was done this time, so there is nothing to make good. When only the database was busy, or all Automations are off, this was no try.
    limits: None when not even they could be read."""
    if isinstance(no, NotNow) or (isinstance(no, Refusal) and no.status == 503):
        STOPPING.wait(FIRST_WAIT)       # the thread waits with it, else it would be taken again at once
        return give_back(run)
    ended = how_it_ended(run, no, limits)
    if ended is None: return
    state, why, until = ended
    if until: try_later(run, until)
    else: finish(run, state, why, run.step, (run.kept or {}).get("wrote", 0))
