"""Was it the person."""

import datetime
import html

from core.api.keys import encrypted
from core.api.nodes.settings import value_of
from core.api.request import outside
from core.api.request.forms import Request
from core.api.request.refusal import Refusal
from core.api.signin import login as logins
from core.api.signin.forms import Login, Pressed
from core.api.signin.host import Host, form_of, one


def pressed_here(host: Host, request: Request, door: str) -> Pressed:
    """They pressed it themselves, on our own page, and are the one the page was opened for. Every page that takes a "yes" asks this, and each
    names its own `door`: a yes to one thing is none to another."""
    login = logins.account_of_login(host, request)
    if login is None: raise Refusal(401, "sign_in", "Sign in.")
    drawn = encrypted.decrypt(one(form_of(request), FIELD), host.key_for("what was drawn"))
    if drawn is None or drawn["door"] != door or not by_hand(host, request):
        raise Refusal(403, "not_pressed", "This was not pressed on a page of ours, or too late. Open the page again.")
    if drawn["login"] != login.id: raise Refusal(403, "start_again", "This page was opened for another login. Open it again.")
    return Pressed(login, drawn["what"], drawn["once"], drawn["until"])


def form_field(host: Host, login: Login, door: str, what: dict, until: int) -> str:
    """What the form of such a page carries, as HTML: what the page shows, for whom it was drawn and for which door. The person cannot change it."""
    drawn = {"login": login.id, "door": door, "what": what, "once": outside.outside().chance(32).hex(),
             "until": datetime.datetime.fromtimestamp(until, datetime.UTC).isoformat()}
    return "<input type=hidden name=%s value='%s'>" % (FIELD, html.escape(encrypted.encrypt(drawn, host.key_for("what was drawn"), until)))


FIELD = "drawn"


def signed_in_again(login: Login | None) -> bool:
    """Did they sign in again just now, in the browser. A key never did, nor a login begun by a code. Where a Keeper of the
    Brain switched the asking off (sign_in_again), any other login counts as if they had."""
    if login is None or login.by_code: return False
    if not value_of("sign_in_again"): return True
    return login.again and outside.outside().clock() < login.at + value_of("signed_in_again_minutes") * 60


def by_hand(host: Host, request: Request) -> bool:
    """A form of this very host, sent by a person's own press. An older browser does not say all of this; what it says must be right."""
    said = request.headers.get
    return (said("origin") == host.origin and said("authorization") is None
            and said("sec-fetch-site") in (None, "same-origin")
            and (said("sec-fetch-mode"), said("sec-fetch-user"), said("sec-fetch-dest")) in ((None, None, None), ("navigate", "?1", "document")))
