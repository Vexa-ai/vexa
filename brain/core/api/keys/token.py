"""The key of a program: one form for all of them."""

import hashlib
import uuid
from datetime import datetime, timezone
from typing import NamedTuple

from core.api.keys.sign import check_signed, sign
from core.api.request import outside
from core.api.request.forms import BROKER, SIGNING_IN, WORKER, Caller
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

HOUR, DAY = 3600, 86400
CLOCKS = 60                 # seconds by which the clocks of two machines may differ


class Token(NamedTuple):
    """What a key says. Everybody who has the key can read it, so it holds ids and no words of a person."""
    id: str
    kind: str
    account: str | None             # who acts by it; None for an agent beside the core
    until: int                      # seconds since 1970
    by: str | None = None           # the Account of the program; for a job, the program that took it
    job: str | None = None
    session: str | None = None      # the one that took the job
    model: dict | None = None       # the person's own Connection, when the Brain asks a model for the job
    acts_for: str | None = None
    grant: str | None = None
    chain: str | None = None        # the first key of the row, when this one renews it


class Kind(NamedTuple):
    longest: int                    # seconds
    noted: bool                     # a Fact on the Account says that it was made
    fields: tuple                   # what else it may say


BY_MACHINE = {                      # signed by the machine's own key, which the API does not have
    "machine": Kind(15 * DAY, True, ()),
    "broker": Kind(15 * DAY, True, ()),
    "agent": Kind(15 * DAY, True, ()),
}
BY_API = {
    "installer": Kind(HOUR, True, ()),
    "program": Kind(60 * 60, True, ("by", "acts_for", "chain")),      # minutes: as in core/sql/nodes/settings.sql#program_key_minutes.most
    # As in core/sql/nodes/settings.sql#job_longest_hours.most. When a job is over the database says at each question: _job_goes_on
    "job": Kind(24 * HOUR, False, ("by", "job", "session", "model", "grant")),
}


def check_token(text: str | None) -> Token | None:
    """Whose it is, which program or job, what it opens, until when, and was it taken back. None: it opens nothing."""
    keys = outside.outside().keys
    for key, kinds in ((keys.machine, BY_MACHINE), (keys.signing and keys.signing.public(), BY_API)):
        said = key and check_signed(text, key.of("key"))
        if said: return _still_good(said, kinds)
    return None


def make_token(account: str | None, for_what: dict, until: int) -> str:
    """Makes one, and leaves a Fact on the Account, for an agent beside the core on that of the Worker. Three may ask:
    server/command.py on the machine itself, never for the Worker; signin/program after a person said yes; tools/taking_jobs.py for
    one job."""
    keys, name = outside.outside().keys, for_what["kind"]
    signing, kinds = (keys.machine_signing, BY_MACHINE) if name in BY_MACHINE else (keys.signing, BY_API)
    kind = kinds.get(name)
    if kind is None or signing is None: raise Refusal(400, "invalid", "This kind of key is not made here.")
    if account == WORKER or (name == "broker") != (account == BROKER): raise Refusal(400, "invalid", "This Account gets no such key.")
    if (account is None) != (name == "agent") or set(for_what) - {"kind", *kind.fields}:
        raise Refusal(400, "invalid", "This does not belong to such a key.")
    if not 0 < until - outside.outside().clock() <= kind.longest:
        raise Refusal(400, "invalid", "Such a key lives %d hours at the most." % (kind.longest // HOUR))
    token = Token(id=str(uuid.UUID(bytes=outside.outside().chance(16), version=4)), account=account, until=until, **for_what)
    if kind.noted and not token.chain:      # the Fact comes first: without it no key
        _note(account or WORKER, {"did": "key_made", "key": token.id, "kind": token.kind, "for": token.by or account or WORKER, "until": _time(until)})
    return sign({name: value for name, value in token._asdict().items() if value is not None}, signing.of("key"))


def take_back(id: str, until: int, account: str | None = None) -> None:
    """From now on it opens nothing, nor what renewed it. `until`: when it would have ended by itself. With an Account a Fact on it says so.
    The key of a job needs no such word: it ends with the job."""
    with as_caller(SIGNING_IN) as base: base.execute("SELECT core_end_login(%s, %s)", (_hash(id), _time(until)))
    if account: _note(account, {"did": "key_taken_back", "key": id})


def _still_good(said, kinds):
    """The signature is real. Is it a key that this signer may make, and does the database still let it in."""
    try: token = Token(**{"account": None, **said})       # what is None is not said in a key
    except TypeError: return None                           # a field nobody knows: made by a newer Brain
    kind = kinds.get(token.kind)
    if kind is None or (token.account is None) != (token.kind == "agent") or token.until - outside.outside().clock() > kind.longest + CLOCKS: return None
    try: return _job_goes_on(token) if token.kind == "job" else _not_taken_back(token)
    except Refusal as no:
        if no.status in (401, 404): return None             # they can act no more, or are not there
        raise                                               # it could not be read, or we asked wrongly: that is no "yes" and no "no"


def _not_taken_back(token):
    account = token.account or WORKER       # a key that is nobody's ends by itself, or is taken back
    with as_caller(SIGNING_IN) as base:
        [(over,)] = base.execute("SELECT core_login_ended(%s, %s) OR core_login_ended(%s, %s)",
                                 (_hash(token.id), account, _hash(token.chain or token.id), account))
    return None if over else token


def _job_goes_on(token):
    """Its end is moved on by each sign of life, and the text of the key stays: so the database says until when."""
    worker = Caller(token.account, "job", session=token.session, grant=token.grant, program=token.by)     # an end is not said here
    with as_caller(worker) as base: found = base.execute("SELECT job, until FROM core_session_of(%s)", (token.session,))
    if not found or found[0].job is None or found[0].job != token.job or found[0].until is None: return None
    return token._replace(until=min(token.until, int(found[0].until.timestamp())))


def _note(account, what):
    with as_caller(SIGNING_IN) as base: base.execute("SELECT core_note_login(%s, %s)", (account, what))


def _hash(id): return hashlib.sha256(b"key " + id.encode()).hexdigest()


def _time(seconds): return datetime.fromtimestamp(seconds, timezone.utc).isoformat()
