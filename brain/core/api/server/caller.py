"""Who is asking, and may they come to this address.

One who shows a key is judged by the key alone, never by a cookie that came beside it. What they may see and change is not decided here:
that is the database's, which is told honestly who this is.
"""

import uuid
from typing import Any, Callable, NamedTuple

from core.api.keys.token import Token, check_token
from core.api.request.forms import NOBODY, Caller, Open, Request
from core.api.request.refusal import Refusal
from core.api.signin import admit
from core.api.signin.host import Host
from core.api.signin.login import Login, account_of_login
from core.api.signin.pressed import signed_in_again


# The words an address names in its «who may come». They are those of shared/contracts/api.
ANYONE = "anyone"                   # alone: no key and no login is looked at. Beside others: whoever shows neither comes as nobody
BROWSER, BY_CODE = "browser", "browser by code"
MACHINE, PROGRAM, JOB, INSTALLER, AGENT, BROKER = "machine", "program", "job", "installer", "agent", "broker"

ANY_BROWSER = (BROWSER, BY_CODE)
SIGNED_IN = (BROWSER, BY_CODE, MACHINE)

THROUGH = {MACHINE: "machine", PROGRAM: "program", JOB: "job", INSTALLER: "installer", AGENT: "agent", BROKER: "connection"}
FROM_INSIDE = (AGENT, BROKER)

GROUP, GROUP_SECONDS = "group", 365 * 24 * 3600     # a cookie, and how long it stays without a write in another Group

HOSTS: dict[str, Host] = {}         # "main" and "confirm", each with a login of its own. start.py puts them in


class Asked(NamedTuple):
    """One request, with all its function needs to know."""
    request: Request
    caller: Caller = NOBODY
    parts: dict[str, str] = {}      # what stood in the {} of the address
    login: Login | None = None
    token: Token | None = None
    open: Callable[[], Open] | None = None      # keeps the answer open, for GET /mcp

    @property
    def host(self) -> Host: return HOSTS[self.request.site]


def token_of(request: Request) -> Token | None:
    """What the key says. None: there is none, or it opens nothing. 503 when it cannot be read whether it still does."""
    if request.site != "main": return None
    word, _, text = request.headers.get("authorization", "").partition(" ")
    return check_token(text.strip()) if word.lower() == "bearer" else None


def caller_of(request: Request, who: tuple = (ANYONE,), parts: dict | None = None, token: Token | None = None, open: Any = None) -> Asked:
    """The Caller, if one of `who` is asking; else why not. Whether they signed in again just now goes along as `fresh`: what needs it, the database says."""
    asked = Asked(request, parts=parts or {}, open=open)
    if who == (ANYONE,): return asked
    if "authorization" in request.headers: return _by_key(asked, who, token)
    login = account_of_login(asked.host, request)       # 403 not_from_here: a write that another site sent
    if login is None:
        if ANYONE in who: return asked
        raise Refusal(401, "sign_in", "Sign in.")
    if (BY_CODE if login.by_code else BROWSER) not in who:
        if login.by_code: raise Refusal(403, "begun_by_code", "This device was let in by a code. Do this where you signed in yourself.")
        raise _not_here()
    return of_login(asked, login)


def of_login(asked: Asked, login: Login | None) -> Asked:
    """The same request, as this person's. For an address that is open to anyone and still asks who is there."""
    if login is None: return asked
    through = "confirm" if asked.request.site == "confirm" else "browser"
    return asked._replace(login=login, caller=Caller(login.account, through, _group(asked.request), fresh=signed_in_again(login)))


def _by_key(asked, who, token):
    """What goes with each way to come in stands in core/sql/nodes. When the key of a job ends, the database knows: it is not said here."""
    if token is None: raise Refusal(401, "sign_in", "This key opens nothing.")
    if token.kind not in who or token.kind in FROM_INSIDE and not asked.request.inside: raise _not_here()
    if not admit.person_still_there(asked.host, token): raise Refusal(401, "sign_in", "Whoever this key acts for is not let in here any more.")
    caller = Caller(token.account, THROUGH[token.kind], _group(asked.request))
    if token.kind == PROGRAM: caller = caller._replace(acts_for=token.acts_for)
    if token.kind == JOB: caller = caller._replace(session=token.session, grant=token.grant, program=token.by)
    if token.kind == INSTALLER: caller = caller._replace(only_look=True)
    if token.kind == AGENT: caller = caller._replace(group=None)
    if token.kind == BROKER: caller = caller._replace(group=None, only_look=True)       # it says no Grant, so it only looks; events.came finds the Grant
    return asked._replace(token=token, caller=caller)


def _group(request):
    """The Group they work in now, when they are in several: the header Brain-Group."""
    said = request.headers.get("brain-group")
    try: return said and str(uuid.UUID(said))
    except ValueError: raise Refusal(400, "invalid", "Brain-Group is the id of a Group.") from None


def group_kept(asked: Asked) -> tuple:
    """The cookie by which this browser is known to have worked in this Group last: the page where a program is let in begins with that one."""
    group = asked.caller.group
    return (asked.host.cookie(GROUP, group, GROUP_SECONDS),) if group and asked.host.cookie_of(asked.request, GROUP) != group else ()


def _not_here(): return Refusal(403, "not_here", "This address is not for this key or login.")
