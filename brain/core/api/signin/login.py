"""A login: a person signed in in a browser.

It is closed into its own cookie and written down nowhere. The database only remembers which ones were ended before their time.
"""

import hashlib

from core.api.keys import encrypted
from core.api.keys.token import DAY
from core.api.nodes.settings import value_of
from core.api.request import outside, remembered, transaction
from core.api.request.a_minute import too_often
from core.api.request.forms import SIGNING_IN, Request
from core.api.request.refusal import Refusal
from core.api.signin import admit, new_account
from core.api.signin.forms import In, Login, Proved
from core.api.signin.host import Host


def let_in(host: Host, proved: Proved, last=None) -> In:
    """The end of every way in: admitted, the Account found or made, the email address remembered, the login begun.
    last(): what can be used only once. It is used when nothing else can refuse any more, so nobody loses it to a «wait a minute»."""
    way = admit.way_of(proved)
    behind = new_account.account_of_signin(way)
    way = admit.admitted(host, way, proved.trusted, behind.brought)
    if proved.why == "again" and (proved.asked_by is None or proved.asked_by.account != behind.account):
        raise Refusal(403, "start_again", "You came back as somebody else than you were. Begin again.")
    too_often("sign in", "%s by %s" % (proved.address, proved.service), value_of("sign_ins_a_minute"))
    new = behind.account is None
    if new: too_often("new account", "all", value_of("new_accounts_a_minute"))
    if last: last()
    account = new_account.make_account(way, behind, proved)
    new_account.save_proved(account, proved, new)
    login = Login(_new_id(), account, way, proved.at, proved.again, False, None, _end(proved.at))
    return In(login, (cookie_for(host, login), *proved.cookies), new, proved.to)


def account_of_login(host: Host, request: Request) -> Login | None:
    """Whose it is, is it alive, and was it begun by a code. One begun by a code ends with the login that approved it."""
    closed = encrypted.decrypt(host.cookie_of(request, COOKIE), host.key_for(COOKIE))
    if not closed: return None
    login = from_kept(closed["login"])
    if login is None or is_over(host, login): return None
    if request.method not in ("GET", "HEAD"): host.only_from_here(request)
    if login.by_code: return login
    longer = login._replace(until=_end(login.at))
    if longer.until - login.until < RENEW_EVERY: return login
    return longer._replace(renewed=cookie_for(host, longer))


def sign_out(host: Host, login: Login) -> tuple[str, ...]:
    """Ends it. Other copies of the API learn it within seconds. When it cannot be written the cookie stays, so that they can try again."""
    until = end_of_memory()
    with transaction.as_caller(SIGNING_IN) as base:
        base.execute("SELECT core_end_login(%s, to_timestamp(%s))", (_key(login.id), until))
    ENDED.keep(login.id, True)
    return (host.no_cookie(COOKIE),)


def begun_by_code(host: Host, approved: Login) -> tuple[Login, str]:
    """The login of another device, and its cookie. It has the times of the one that said yes: nobody signed in anew, and it ends with it."""
    login = approved._replace(id=_new_id(), again=False, by_code=True, approved_by=approved.id, renewed=None)
    return login, cookie_for(host, login)


def is_over(host: Host, login: Login) -> bool:
    """Too old, ended by hand, its Account gone, or its way in closed since."""
    if longest(login.at) <= outside.outside().clock() or not admit.still_admitted(host, login.account, login.way): return True
    return any(_was_ended(id, login.account) for id in (login.id, login.approved_by) if id)


def end_of_memory() -> int:
    """Until when the database remembers that something was ended: the longest it can, whatever the Settings are now. A login or a program was
    given its end by the Settings of its own time, and none of them goes above 90 days."""
    return int(outside.outside().clock()) + LONGEST


def longest(at: int) -> int:
    """How long one who signed in then may stay signed in at the most, however much the login is used."""
    return at + value_of("login_longest_days") * DAY


def cookie_for(host: Host, login: Login) -> str:
    seconds = login.until - int(outside.outside().clock())
    return host.cookie(COOKIE, encrypted.encrypt({"login": to_keep(login)}, host.key_for(COOKIE), login.until), seconds)


def to_keep(login: Login) -> dict:
    """What can be closed into a text; from_kept opens it."""
    return {**login._asdict(), "way": login.way._asdict(), "renewed": None}


def from_kept(kept: dict) -> Login | None:
    """None: it has not the fields of today, for a release came in between. Then they sign in once more."""
    try: login = Login(**{**kept, "way": admit.way_from(kept["way"])})
    except (KeyError, TypeError): return None
    return login if login.way else None


COOKIE = "login"
# A wall, no Setting: no login, key or signature lives longer, for the database remembers no longer that one was ended (core_longest_kept in core/sql/access/passes.sql).
LONGEST = 90 * DAY                  # as in core/sql/nodes/settings.sql#login_longest_days.most
RENEW_EVERY = 3600                  # a login in use is prolonged at most so often, so that not every answer sets a cookie
ENDED = remembered.Memory(15)       # the id of a login -> was it ended. So soon a sign-out counts in every process


def _was_ended(id, account):
    ended = ENDED.get(id)
    if ended is None:
        with transaction.as_caller(SIGNING_IN) as base: ended = base.execute("SELECT core_login_ended(%s, %s)", (_key(id), account))[0][0]
        ENDED.keep(id, ended)
    return ended


def _end(at): return min(int(outside.outside().clock()) + value_of("login_days") * DAY, longest(at))


def _new_id(): return outside.outside().chance(16).hex()


def _key(id): return hashlib.sha256(("login\0" + id).encode()).hexdigest()
