"""What the program gets: a key that lives an hour, and a text to renew it with.

All keys made from one yes are one row. Each says the first of its row, so one word ends them all. The refusals are in the words of OAuth.
"""

import hashlib
import hmac
import re

from core.api.keys import encrypted, token
from core.api.keys.as_text import text_of
from core.api.keys.token import DAY
from core.api.nodes.settings import value_of
from core.api.request import outside, transaction
from core.api.request.forms import SIGNING_IN, Caller
from core.api.request.refusal import Refusal
from core.api.signin import admit
from core.api.signin.host import Host
from core.api.signin.login import end_of_memory
from core.api.signin.program import register


def give_tokens(host: Host, form: dict[str, str]) -> dict:
    """Turns the code into a key, and renews it. Only an answer about the code is `invalid_grant`: a program that hears so throws away what
    it has. When something could not be read it hears 503, and asks again."""
    if form.get("client_secret"): raise Refusal(401, "invalid_client", "a program has no secret here")
    if register.program_of(host, form.get("client_id")) is None: raise Refusal(401, "invalid_client", "this Brain does not know this program")
    if form.get("resource", register.resource(host)).rstrip("/") != register.resource(host):
        raise Refusal(400, "invalid_target", "resource: " + register.resource(host))
    if form.get("grant_type") == "authorization_code": return _for_a_code(host, form)
    if form.get("grant_type") == "refresh_token": return _renewed(host, form)
    raise Refusal(400, "unsupported_grant_type", "authorization_code or refresh_token")


def programs_of(caller: Caller) -> list[dict]:
    """Which programs act for me, since when, and when each last came. Where a key goes stands only in the Fact, and nodes/read gives Facts in pages and not by their
    word: so it is asked here, as the person, about themselves."""
    with transaction.as_caller(caller) as base:
        programs = base.execute("SELECT program, name, since, given, last_worked, at_group FROM core_programs_of(%s)", (caller.account,))
        homes = dict(base.execute("SELECT DISTINCT ON (body->>'program') body->>'program' AS program, body->>'home' AS home FROM fact"
                                  " WHERE node = %s AND source = 'signin' AND body->>'did' = 'program_let_in'"
                                  " ORDER BY body->>'program', id DESC", (caller.account,)))
    return [{"id": one.program, "name": one.name, "home": homes.get(one.program), "since": int(one.since.timestamp()),
             "last_worked": one.last_worked and int(one.last_worked.timestamp()), "given": one.given, "group": one.at_group} for one in programs]


def works_in(caller: Caller, program: str, group: str | None) -> None:
    """In which Group it writes from now on when it says none: one the person works in. None: it has to say."""
    with transaction.as_caller(caller) as base: base.execute("SELECT core_program_works_in(%s, %s, %s)", (caller.account, program, group))


def revoke(caller: Caller, program: str) -> None:
    """Takes the key back, and ends the program's Rights. Its Account is over, and by that every key it has, on every computer."""
    with transaction.as_caller(caller) as base: base.execute("SELECT core_end_program(%s, %s)", (caller.account, program))


def give_back(host: Host, form: dict[str, str]) -> None:
    """The program itself gives one key back, and its whole row ends (RFC 7009). The same program on another computer goes on. A key we do
    not know is no fault: it opens nothing, and that is what was asked for."""
    text = form.get("token")
    row = encrypted.decrypt(text, host.key_for(RENEW))
    if row: return token.take_back(row["chain"], end_of_memory())
    known = token.check_token(text)
    if known and known.kind in ("program", "installer"): token.take_back(known.chain or known.id, end_of_memory())


RENEW = "renewing a program"
AGAIN = 120         # seconds in which the same renewal may be asked for once more: its answer may have been lost on the way


def _for_a_code(host, form):
    code = encrypted.decrypt(form.get("code"), host.key_for("code of a program"))
    if code is None or code["client"] != form["client_id"] or form.get("redirect_uri", code["address"]) != code["address"]:
        raise _invalid("the code is not good")
    if not _asked_for_it(form.get("code_verifier"), code["challenge"]): raise _invalid("the code_verifier does not fit")
    if not admit.still_admitted(host, code["person"], admit.way_from(code["way"])): raise _invalid("this person is not let in any more")
    row = {name: code[name] for name in ("client", "address", "program", "person", "way")} | {"ends": code["began"] + value_of("program_longest_days") * DAY}
    given = _keys(host, row, outside.outside().chance(32).hex())
    # Used up only now, when there is a key to give: whoever hears "try again" can do so with the same code.
    with transaction.as_caller(SIGNING_IN) as base:
        first = base.execute("SELECT core_use_once(%s, to_timestamp(%s))", (_hash("code", code["once"]), code["until"]))[0][0]
    if not first: raise _invalid("the code was used")
    return given


def _renewed(host, form):
    """A renewal works once. The same text long after its answer means that somebody has a copy, and nobody can tell which of the two is the
    program: so the whole row ends."""
    row = encrypted.decrypt(form.get("refresh_token"), host.key_for(RENEW))
    if row is None or row["client"] != form["client_id"]: raise _invalid("the refresh_token is not good")
    if not admit.still_admitted(host, row["person"], admit.way_from(row["way"])): raise _invalid("this person is not let in any more")
    now = int(outside.outside().clock())
    with transaction.as_caller(SIGNING_IN) as base:
        used, once_more = _hash("renewal", row["once"]), _hash("renewal again", row["once"])
        first = base.execute("SELECT core_use_once(%s, to_timestamp(%s))", (used, row["until"]))[0][0]
        if first: base.execute("SELECT core_use_once(%s, to_timestamp(%s))", (once_more, now + AGAIN))
        good = first or base.execute("SELECT core_was_used(%s)", (once_more,))[0][0]
    if not good:
        token.take_back(row["chain"], end_of_memory())
        raise _invalid("the refresh_token was used before")
    # The next one follows from this one, so that an answer that is sent again gives the same row, and not two.
    return _keys(host, row, _hash("next", row["once"]))


def _keys(host, row, once):
    """One key, and what renews it. The key is looked at before it is given: when its row or its program was ended, it opens nothing."""
    if not register.may_go_to(row["address"]): raise _invalid("no key goes to the address of this program any more")
    now = int(outside.outside().clock())
    until = min(now + value_of("program_key_minutes") * 60, row["ends"])
    if until <= now: raise _invalid("the person must let it in once more")
    account, for_what = row["person"], {"kind": "installer"}
    if row["program"]: account, for_what = row["program"], {"kind": "program", "by": row["program"], "acts_for": row["person"]}
    if "chain" in row: for_what["chain"] = row["chain"]
    try: text = token.make_token(account, for_what, until)
    except Refusal as no:       # its Account can act no more, or is not there. Anything else is no answer about the program
        raise _invalid("this program was ended") if no.status in (401, 404) else no
    if row["program"] is None:          # an installer: it looks as the person, for an hour, and is not renewed
        return {"access_token": text, "token_type": "Bearer", "expires_in": until - now, "scope": "look"}
    made = token.check_token(text)
    if made is None: raise _invalid("this program was ended")
    ends = min(now + value_of("program_unused_days") * DAY, row["ends"])
    renew = {**row, "chain": made.chain or made.id, "once": once, "until": ends}
    return {"access_token": text, "token_type": "Bearer", "expires_in": until - now, "scope": "brain",
            "refresh_token": encrypted.encrypt(renew, host.key_for(RENEW), ends)}


def _asked_for_it(verifier, challenge):
    """Whoever brings the code is whoever began (RFC 7636): only they know what the challenge was made from."""
    if not isinstance(verifier, str) or not re.fullmatch(r"[A-Za-z0-9\-._~]{43,128}", verifier): return False
    made = text_of(hashlib.sha256(verifier.encode()).digest())
    return hmac.compare_digest(made, challenge)


def _invalid(say): return Refusal(400, "invalid_grant", say)


def _hash(what, once): return hashlib.sha256(("program %s\0%s" % (what, once)).encode()).hexdigest()
