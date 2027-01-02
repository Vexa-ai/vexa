"""What an agent has open, and which job it has. Both stand in the database, so a restart or another process of the API changes nothing."""

import json
import uuid
from typing import NamedTuple

from core.api.nodes.asked import id_of
from core.api.nodes.form import read_lines
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.tools import job_form

_HEARS = []     # who wants to know at once that a session has something else open, or another job


class Now(NamedTuple):
    """What a session has at this moment."""
    open: str | None = None
    job: str | None = None
    job_rev: int | None = None


class Job(NamedTuple):
    """What the Package says of the job of a session."""
    work: dict

    @property
    def asks_first(self):
        """What it wants to change waits for the person."""
        return bool(self.work.get("asks_first"))

    def part_of(self, name):
        """Which part of the job the Tool of this name does, or None: it is one of the others."""
        return job_form.part_in_job(self.work, name)


class OpenNode(NamedTuple):
    """The open Node, as the caller sees it at this moment."""
    id: str
    kind: str
    rev: int
    body: dict
    facts: dict             # kind of Fact -> the newest of that kind
    may_change: bool


# ---- what an agent does with its session

def begin(caller):
    """* A new session. The key of a job has one already: that is given back, and no other is begun."""
    if caller.through == "job" and caller.session:
        return caller.session
    with as_caller(caller) as base:
        [(session,)] = base.execute("SELECT core_new_session()::text")
    return session


def open_node(caller, session, node):
    """* Opens a Node: from now on the Tools that fit it are offered."""
    node = id_of(node, "node")
    with as_caller(caller) as base:
        [(kept,)] = base.execute("SELECT core_open_in(%s, %s)", (session, node))
    if not kept:
        raise gone()
    say_changed(session)
    return {"open": node}


# ---- who hears of it

def when_opened(tell):
    """* tell(session) is called when it has something else open, or another job. It comes back at once and refuses nothing."""
    _HEARS.append(tell)


def say_changed(session):
    for tell in _HEARS:
        tell(session)


# ---- what the other files here ask

def in_session(caller, said):
    """* The caller, with the session that their program says it works in. A job has its own and no other."""
    if said is None or said == caller.session:
        return caller
    if caller.session:
        raise gone()
    try:
        said = str(uuid.UUID(said))
    except ValueError:
        raise gone() from None
    with as_caller(caller) as base:
        if not base.execute("SELECT open FROM core_session_of(%s)", (said,)):
            raise gone()
    return caller._replace(session=said)


def now_in(caller):
    """What is open and which job it is. Without a session: nothing. The key of a job that is over is let into no write: it hears `over`, and not that it
    should sign in, which an agent with such a key cannot."""
    if caller.session is None:
        return Now()
    try:
        with as_caller(caller) as base:
            found = base.execute("SELECT open, job, job_rev FROM core_session_of(%s)", (caller.session,))
    except Refusal as no:
        if caller.through == "job" and no.why == "sign_in":
            raise _over() from no
        raise
    if not found:
        raise gone()
    return Now(*found[0])


def at_a_job(caller):
    """* By the key of one, or in a chat that has one: it works in the one Group of that job, and is given no more than it asked for."""
    return caller.through == "job" or now_in(caller).job is not None


def job_of(caller, now):
    """The job of this session as its Package declared it, or None. An agent with a login of its own has the Rights of its person, and is not held to a job
    that is no more. The key of a job opens nothing without it: 409 over, whether the session has none any more or its Node is gone."""
    work = None
    if now.job is not None:
        try:
            work = job_form.work_of(job_form.Written(caller, now.job))
        except Refusal as no:
            if no.why != "not_found":
                raise
    if work is None and caller.through == "job":
        raise _over()
    return None if work is None else Job(work)


def look(base, node, facts=()):
    """The Node as the caller sees it now, with the newest Fact of each of these kinds, or None: not there, or not to be seen. In an open write, because a
    Tool looks once before its Steps and once more in the write itself."""
    if node is None:
        return None
    line = read_lines(base, [node], {"body": True}).get(node)
    if line is None or line.ended:
        return None
    newest = {}
    for kind in sorted(facts):
        for fact in read_lines(base, [node], {"facts": {"most": 1, "kinds": [kind]}})[node].facts["lines"]:
            newest[kind] = fact["body"]
    return OpenNode(line.id, line.kind, line.rev, json.loads(line.body), newest, line.may_change)


def _over():
    return Refusal(409, "over", "This job is over, or it is not there any more.")


def gone():
    return Refusal(404, "no_session", "This session is over, or it is not yours. Begin a new one.")
