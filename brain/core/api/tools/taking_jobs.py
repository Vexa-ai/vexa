"""One way to take a job, for an agent inside and one outside, with a key or in a chat: what waits for me, that I alone have it, a sign that I am still at it, and putting it down.

The agent beside the core sees the jobs of all who let an agent work for them; a program sees only those of the person who let it in, where that person let it
change something. The key is the same but for one thing: only the agent beside the core may use with it the model whose key the person keeps at the Broker. The
person pays for it, within a limit of their own, or the Brain does (payer.py); an agent outside has a model of its own. Which Nodes are work, a Package declares: job_form.py.

A job that lasts, such as listening to a call, goes the same way as any other.

caller: request/forms.Caller. Refusals: request/refusal, and 401 sign_in and 503 busy at every door. The form of a job, of each answer and of what a
Package declares: shared/contracts/jobs.
"""

import json

from core.api.changes.wait import wait_for_change
from core.api.connections.model import may_search
from core.api.keys.token import DAY, HOUR, make_token
from core.api.nodes import settings
from core.api.nodes.form import read_lines
from core.api.request.forms import Caller
from core.api.request.outside import outside
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.tools import job_form, payer
from core.api.tools.job_form import NO_SUCH_JOB, Written
from core.api.tools.list import plain_name
from core.api.tools.names import quoted
from core.api.tools.session import begin, gone, now_in, say_changed

NAMED_AT_ONCE = 50      # many more than are ever at work at once, and still a short answer. What is not named says so by `more`


# ---- what waits

def waiting_work(caller, seconds=0):
    """* What waits for this agent, the oldest first. Only work that a person asked for by their own press, or let an Automation ask for by a Grant, and
    only while the Grant for work by an agent lives. Which of these it was is a Fact the core wrote; a word in the Node counts for nothing.

    caller: through "agent", or a program. seconds: how long to wait when there is nothing.
    -> {"jobs": [{"node", "rev", "title", "for", "asked_at"}], "more": bool}, or Waits that ends in it; an empty list is an answer, not a refusal.
    A job is not named while an agent has it; one whose agent fell silent waits here again. The agent beside the core is named none while as many models are being asked
    as the Settings allow; an agent with a model of its own is not counted.
    One that somebody sees outside its Group is not named, for nobody who works by itself may write in it: why_untaken says so where it is asked for.
    Refuses: 403 not_allowed: any other caller; that only these two come to this address at all, the server sees to (server/addresses.py)."""
    def look():
        waiting = _waiting(caller, most=NAMED_AT_ONCE + 1)
        named = [{"node": job.node, "rev": job.rev, "title": job.title, "for": job.account, "asked_at": job.asked_at.isoformat()} for job in waiting]
        return {"jobs": named[:NAMED_AT_ONCE], "more": len(named) > NAMED_AT_ONCE} if named else None

    nothing = {"jobs": [], "more": False}
    if seconds <= 0: return look() or nothing
    return wait_for_change(None, seconds, look).otherwise(nothing)


def _waiting(caller, node=None, most=1):
    """What the database lets this agent take: that the person asked and that their Grant lives is asked there, in one question. Asked for one Node, it
    names it also when somebody has it or it is over: which of the two it is, the taking says.
    -> rows of node, rev, title, account, by_grant, asked (the Fact), asked_at"""
    paid = caller.through == "agent"            # by its person: so a job for which they chose no model is not named to it
    kinds = [{"kind": work["kind"], "title": work["title"], **(payer.paid_by(work) if paid and "model" in work else {})}
             for work in job_form.declared() if node or not paid or "model" in work]
    if not kinds: return []
    with as_caller(caller) as base:
        return base.execute("SELECT node::text, rev, title, account::text, by_grant::text, asked, asked_at FROM core_waiting_jobs(%s::jsonb, %s, %s)",
                            (json.dumps(kinds), node, most))


def why_untaken(caller, node):
    """* Why nobody takes this job that waits, in the words of the database: its person did not say yes, nobody asks for it as it stands now, or who is in the way, by name as
    far as the caller sees them. None: nothing is in the way, or no job waits here.

    node: as read.get_node gives it. Only a Node whose Kind is work is asked of the database."""
    if node["kind"] not in {work["kind"] for work in job_form.declared()}: return None
    with as_caller(caller) as base: return base.execute("SELECT core_why_waits(%s)", (node["id"],))[0][0]


# ---- taking one

def key_for(caller, node):
    """* Takes this job and gives a key for it, in the name of the person who asked for it. The database lets one alone have it, so two agents never have a
    key for one job. Refused or broken off, there is no key and nobody has the job.

    caller: as above. node: the id.
    -> {"key", "until", "job"}; "job" in the form of shared/contracts/jobs, its "model" only for the agent beside the core. The key says for whom, which
    job, which session, which program if it was one, and the model. When it ends is not in it: that is asked of the session at each request.
    With a program the key carries both, the job and the program, and the database asks both: it reaches no further than the program's own Rights.
    Refuses: 403 not_allowed, in the words of the rules: whoever works by itself may not write in it, such as when somebody sees it outside its Group; 404 not_found: no such job
    for this caller: not there, not work, asked for by nobody, the Grant ended, or not theirs, all in the same words; 409 taken: an agent has it, be it this one; 409 over;
    409 refused: its Node lacks something its Package says it has, or not everybody in the Group where it stands sees what it is about, or the person chose no model for it,
    and then only an agent with a model of its own may do it; 429 limit."""
    waiting = _waiting(caller, node)
    if not waiting: raise Refusal(404, "not_found", NO_SUCH_JOB)
    press, = waiting
    program = caller.account if caller.through == "program" else None

    person = Caller(press.account, "job", grant=press.by_grant, program=program)
    person = person._replace(session=begin(person))
    written = Written(person, node)
    work = job_form.work_of(written)
    job = job_form.read_job(written, work)
    model = None
    if not program:
        model, job["most_cents"] = payer.model_for(written, work, press)
        if model["use"] == "task" and "for_all" not in model and not may_search(person.account, model["connection"]):
            model["use"], job["search"] = "chat", None          # it is done all the same, by what the Brain has
        job["model"] = {name: model[name] for name in ("name", "connection")}
    by_whom = {"asked": press.asked, "grant": press.by_grant, "program": program, "paid": bool(model)}
    terms = {**_terms(written, work), **{name: value for name, value in by_whom.items() if value is not None}}
    how_stands = job_form.where_how(written, work)
    longest = min(settings.value_of("job_longest_hours") * HOUR, DAY)       # asked for now: inside the write no second one may be opened

    with as_caller(person) as base:
        taken = take(base, person.session, node, written.rev, terms)
        job_form.must_all_be_seen(base, {written.asked(work).id, *job["about"]})
        job["how"] = job_form.how(base, *how_stands)            # read once the job is taken, so as whoever has it sees it: in the one Group it works in
        job["reached"], job["micro_usd"] = taken.place, taken.micro_usd if model else None
        # Made inside the write: when it cannot be made, the job is not taken either. Its text says a day at the most; its real end the session says.
        for_what = {"kind": "job", "by": program, "job": node, "session": person.session, "grant": press.by_grant, "model": model}
        key = make_token(press.account, for_what, int(outside().clock() + longest))
    return {"key": key, "until": taken.until.isoformat(), "job": job}


def terms_in_chat(caller, node):
    """* What an agent in a chat is held to when it takes this job there. It gets no key: it acts by its person's own Rights and pays with nothing of theirs,
    so nobody has to have asked for the job. Asked before the write in which the job is taken.

    caller: with a session. node: the id. -> the terms of core_take_job (core/sql/work/README.md), without asked, grant, program and paid.
    Refuses: 404 not_found: no work, or not there; 409 refused: the job is not whole."""
    written = Written(caller, node)
    return _terms(written, job_form.work_of(written))


def take(base, session, node, rev, terms):
    """Takes it, in an open write: nobody else has it meanwhile, and all the session writes from now on says for which job. rev: the version that was read.
    -> a row of until, place (how far the one before got), micro_usd. Once the write is done, `say_changed` of session.py is called for a chat."""
    try: found = base.execute("SELECT until, place, micro_usd FROM core_take_job(%s, %s, %s, %s::jsonb)", (session, node, rev, json.dumps(terms)))
    except Refusal as no:
        if no.why != "changed": raise
        raise Refusal(409, "changed", no.say, **no.more) from None      # it stays changed: without its cause the write is not begun again
    if not found: raise gone()
    return found[0]


def who_has_it(caller, node):
    """The refusal for a job that somebody else has, with their name when the caller sees them. Asked in a write of its own, for the one refused is over."""
    with as_caller(caller) as base:
        [(held,)] = base.execute("SELECT core_job_holder(%s)::text", (node,))
        line = read_lines(base, [held], {"body": {"fields": ["title", "name"]}}).get(held) if held else None
    if not held: return Refusal(409, "taken", "Somebody else had this job, and put it down just now. Ask again.")
    if held == caller.account: return Refusal(409, "taken", "Another agent of yours has this job.")       # by a key: a chat of yours would have given it up
    said = json.loads(line.body) if line else {}
    name = said.get("title") or said.get("name")
    return Refusal(409, "taken", "%s has this job." % (quoted(name, 80) if name else "Somebody else"))


def _terms(written, work):
    """What the database holds whoever has this job to. `last_stage`: the stage of what it follows at which all is over."""
    waits = work["waits"]
    terms = {"ends": {"field": waits["field"], "values": waits["ends"]}}
    if "follows" in work:
        last = work["follows"]["over_when"]
        terms["follows"] = written.one(work["follows"]["link"])
        terms["last_stage"] = {"node": terms["follows"], "field": last["field"], "values": last["values"]}
    return terms


# ---- still at it

def go_on(base, session, place):
    """* Still there, and this far. Prolongs the time for which this session has the job; the text of a key stays the same. doing.py calls it when the
    Tool that the job names as "reached" is called, before the Tool's own steps and in the same write: refused here, the Tool wrote nothing.

    session: the one that has it. place: a text of at most 200 characters, from the answer of the Tool that hears; None: as far as before, but alive, as a
    agent says it that hears nothing new. base: the open write. The same twice does no harm.
    -> {"until": time}: from now as long as an agent may be silent, never past the longest time of a job, the end of what it follows, of the person's Grant,
    or of the program's Rights.
    Refuses: 400 invalid: a longer place; 404 no_session; 409 over: the job is, or it was put down, or it was silent too long; 409 taken: another has it."""
    until, = base.execute("SELECT core_still_at_it(%s, %s)", (session, place))[0]
    if until is None: raise Refusal(404, "no_session", "This session is gone. Take the job again.")
    return {"until": until.isoformat()}


def beside_heard(caller, tool):
    """* What a job is told beside the answer of a Tool that hears: whether what it follows is over, and whether anything is written before that. Asked
    anew each time, of what its person said in the middle too: so they can switch it off.

    caller: with a session: of the key of a job, or of a chat that took one. tool: the name by which one was called. -> {"over": bool, "live": bool}; {} for any other Tool."""
    tool = plain_name(caller, tool)
    if not any(tool == work["follows"]["hear"] for work in job_form.declared() if "follows" in work): return {}
    with as_caller(caller) as base: mine = base.execute("SELECT job::text, core_job_said(job) AS said FROM core_session_of(%s)", (caller.session,))
    if not mine or mine[0].job is None: return {}
    written = Written(caller, mine[0].job)
    work = job_form.work_of(written)
    if tool != work.get("follows", {}).get("hear"): return {}
    over = work["follows"]["over_when"]
    stage = job_form.field_there(caller, written.one(work["follows"]["link"]), over["field"])
    live = work["listens"]["live"]                   # what the person said last; else as it was asked for
    return {"over": stage is None or stage in over["values"],           # gone, or not this person's to see any more: over too
            "live": {**written.asked(work).body, **(mine[0].said or {})}.get(live) is True}


# ---- putting it down

def leave(base, session):
    """Done or given up, in the write of the last word. How far it got stays, for whoever takes it next."""
    [(left,)] = base.execute("SELECT core_leave_job(%s)", (session,))
    if not left: raise gone()


def puts_down_what_it_lost(caller, node, name):
    """A chat was silent too long and lost its job. Until it takes it anew or puts it down, the database lets it write nothing in it: not the last word of the
    Tool that puts it down either. So that is done here alone. -> was this that Tool, and is it done. Any other Tool only hears the refusal: put down for
    it, its next try would pass as a word of the person, and stop whoever has the job now."""
    if now_in(caller).job is not None or job_form.part_in_job(job_form.work_of(Written(caller, node)), name) != "put_down": return False
    with as_caller(caller) as base: leave(base, caller.session)
    say_changed(caller.session)
    return True
