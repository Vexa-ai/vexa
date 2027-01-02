"""What waits for a person's yes on the confirm page.

Whoever may not do a thing themselves asks for it here: the installer's key, an agent. What waits is a Node of the person, of the Kind Waiting and
under the name of the request, so it is kept once. The person's yes and what it allows are one write; until then nothing is done.

The key that asks writes nothing by this: the API keeps the question itself, as `asks`, which may make this one Node and nothing else."""

import hashlib
import json
from datetime import datetime, timedelta

from core.api.nodes import settings
from core.api.nodes.asked import id_of
from core.api.nodes.form import NOT_FOUND, read_lines
from core.api.nodes.once import answered
from core.api.nodes.write import write
from core.api.request.forms import Caller
from core.api.request.outside import outside, this_moment
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

WITH_ANSWER = {"body": True, "facts": {"most": 20}}


def ask(caller, request, what, does, sent):
    """Keeps what is asked for. what: which door does it, `install` or a Tool; does: what that door is to be called with; sent: the hash the number of the
    request stands for. -> {waits: id, confirm: address}. The same request again gives the same. Who asks is kept with it: the person sees it before they
    press, and it is part of the text their yes holds for.
    Refuses: 409 does_not_fit where there is no confirm page. Kept there, it would wait for a press that nobody can make."""
    if not outside().settings["confirm_origin"]:
        raise Refusal(409, "does_not_fit", "This needs a person's yes, and this Brain has no page where one is given.")
    until = this_moment() + timedelta(days=settings.value_of("yes_days"))
    body = {"kind": "Waiting", "what": what, "does": does, "request": request, "sent": sent, "until": until.isoformat(), "asked_by": _who_asks(caller)}
    [made] = write(_asks(caller), [{"op": "make", "key": _name(request), "body": body}])["results"]
    return _waits(made["id"])


def how_it_stands(caller, request, sent):
    """What became of a request that was asked before. -> {waits, confirm} while nobody pressed; {done: [...]} after a yes: the answer
    to what was done by it; None when it was never asked.
    Refuses: 403 said_no; 410 too_late; 409 request_reused: the number came with something else; 409 already_done: the answer is no longer kept."""
    asks = _asks(caller)                                      # a program may not see the Node: it is its person's
    with as_caller(asks) as base:
        [(id,)] = base.execute("SELECT core_id_of_key(%s, %s)", (asks.account, _name(request)))
        line = read_lines(base, [id], WITH_ANSWER).get(id) if id else None
        if line is None:
            return None
        body, answer = json.loads(line.body), _answer(line)
        if body["sent"] != sent:
            raise Refusal(409, "request_reused", "This number was sent before with something else.")
        done = answered(base, request, sent) if answer == "yes" else None       # it is kept once, under the person
    if answer == "no":
        raise Refusal(403, "said_no", "The person said no.")
    if done is not None:
        return {"done": done}
    if answer == "yes":
        raise Refusal(409, "already_done", "The person said yes, and it was done.")
    if _is_late(body):
        raise Refusal(410, "too_late", "Nobody said yes in time. Ask again with a new number.")
    return _waits(line.id)


def what_waits(caller, id):
    """For the confirm page: what this person is asked. -> {id, rev, hash, what, does, request, until, asked_by}; `hash` stands for the very text
    they see. asked_by: the program that asks, else the Account; the person themselves when it came by a key of theirs that names no program.
    Refuses: 404 not_found; 410 too_late; 409 already_done: it was answered."""
    id = id_of(id)
    with as_caller(caller) as base:
        line = read_lines(base, [id], WITH_ANSWER).get(id)
    if line is None or line.kind != "Waiting" or line.by != caller.account:
        raise Refusal(404, "not_found", NOT_FOUND)
    body = json.loads(line.body)
    if _answer(line):
        raise Refusal(409, "already_done", "This was answered already.")
    if _is_late(body):
        raise Refusal(410, "too_late", "It is too late for this one. It has to be asked again.")
    return {"id": id, "rev": line.rev, "hash": hashlib.sha256(line.body.encode()).hexdigest(),
            **{field: body[field] for field in ("what", "does", "request", "until", "asked_by")}}


def who_asks(caller, waiting):
    """For the confirm page: the name of the program that asks, as the person let it in; None when it is none of theirs that is still let in. A program is no Node
    that its person sees, so it is asked for here."""
    with as_caller(caller) as base:
        rows = base.execute("SELECT name FROM core_programs_of(%s) WHERE program = %s", (caller.account, waiting["asked_by"]))
    return rows[0][0] if rows else None


def note(base, waiting, choice):
    """The press itself, `yes` or `no`, in an open write of the confirm page. waiting: from what_waits. With a yes this is the `first` of the write it allows,
    so either both stand or neither. The database refuses it when it did not come through that page, when the text is another by now, and a second time."""
    approves = {name: waiting[name] for name in ("rev", "hash")}
    base.execute("SELECT core_note_confirmed(node => %s, rev => %s, answer => %s::jsonb)",
                 (waiting["id"], waiting["rev"], json.dumps({"choice": choice, "approves": {"node": waiting["id"], **approves}})))
    base.execute("SELECT core_end_node(%s, 'answered')", (waiting["id"],))


def say_no(caller, waiting):
    """A no: nothing else is written."""
    with as_caller(caller) as base:
        note(base, waiting, "no")


def _asks(caller):
    """Who keeps the question: the person behind the caller, by the one way in that may do only this."""
    return Caller(caller.judged, "asks", caller.group, caller.until)


def _who_asks(caller):
    """The program that took the job, or the Account that came: of a program its own."""
    return caller.program or caller.account


def _name(request):
    return "yes:" + request


def _waits(id):
    return {"waits": id, "confirm": "%s/r/%s" % (outside().settings["confirm_origin"], id)}


def _answer(line):
    """What the person said, or None. Only the core writes a Fact with this source."""
    return next((fact["body"]["choice"] for fact in line.facts["lines"] if fact["source"] == "confirm"), None)


def _is_late(body):
    return datetime.fromisoformat(body["until"]) <= this_moment()
