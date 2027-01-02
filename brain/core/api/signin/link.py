"""Signing in by a link. A command on the machine itself prints it.

For a Brain with no service to sign in with, and for the made-up people of a trial beside one. No request makes a link: whoever can run the command holds the key it is closed with anyway.
"""

import datetime
import hashlib
import html

from core.api.keys import encrypted
from core.api.nodes.settings import value_of
from core.api.request import outside, transaction
from core.api.request.forms import SIGNING_IN, Page, Request
from core.api.request.refusal import Refusal
from core.api.signin import login as logins
from core.api.signin import admit, new_account, pressed, provider
from core.api.signin.forms import In, Login, Proved
from core.api.signin.host import Host, one, own_path
from core.api.signin.look import BY_A_LINK, page


def make_link(host: Host, address: str) -> dict:
    """For this one host: a link of the main host opens nothing on that of the confirm page. Leaves a Fact on the Account. Somebody who was never here has none yet; then nothing is left."""
    address = address.strip().lower()
    if not provider.by_link(address): raise Refusal(403, "not_by_link", "People sign in here with a service, and not by a link.")
    if len(address) > 254 or not admit.ADDRESS.fullmatch(address): raise Refusal(400, "invalid", "This is not an email address.")
    until = int(outside.outside().clock()) + value_of("link_minutes") * 60
    account = new_account.account_of_signin(admit.way_of(_proved(address))).account
    if account:
        said = {"did": "link_made", "until": datetime.datetime.fromtimestamp(until, datetime.UTC).isoformat()}
        with transaction.as_caller(SIGNING_IN) as base: base.execute("SELECT core_note_login(%s, %s)", (account, said))
    link = encrypted.encrypt({"address": address, "once": outside.outside().chance(32).hex(), "until": until}, host.key_for("link"), until)
    return {"link": "%s/api/auth/link?t=%s" % (host.origin, link), "until": until}


def sign_in_again(host: Host, to: str, login: Login | None) -> Page:
    """Asks this person to prove that it is still them, and keeps in their browser where they go on afterwards. We cannot send them a link: the Brain sends no
    letters."""
    if not own_path(to): raise Refusal(400, "bad_address", "One can come back only to a page of this Brain.")
    if login is None: return page("Sign in", BY_A_LINK)
    until = int(outside.outside().clock()) + GOES_ON
    closed = encrypted.encrypt({"to": to, "asked_by": logins.to_keep(login)}, host.key_for(COOKIE), until)
    return page("Sign in again", "<p>You are <b>%s</b>. Open your sign-in link again, in this browser.</p>"
                "<p class=quiet>A link opens once. If yours was used, ask for a new one where you got it.</p>" % html.escape(login.address))._replace(cookies=(host.cookie(COOKIE, closed, GOES_ON),))


def open_link(host: Host, request: Request) -> Page | In:
    """Lets in once, when pressed. To open it only shows the button: a program that looks at links in letters must not use it up."""
    link = encrypted.decrypt(one(request.query, "t"), host.key_for("link"))
    if link is None: raise Refusal(410, "used_or_late", "This link is not good any more. Ask for a new one.")
    if not provider.by_link(link["address"]): raise Refusal(403, "not_ours", "People sign in here with a service, and not by a link.")
    key = hashlib.sha256(("link\0" + link["once"]).encode()).hexdigest()
    with transaction.as_caller(SIGNING_IN) as base: used = base.execute("SELECT core_was_used(%s)", (key,))[0][0]
    if used: raise _used()              # before anything is counted: else whoever has a used one could keep its person out by pressing it
    if request.method == "GET":
        return page("Sign in", "<p>You sign in as <b>%s</b>.</p><form method=post><p class=do><button class=go>Sign in</button></p></form>" % html.escape(link["address"]))
    if not pressed.by_hand(host, request): raise Refusal(403, "not_ours", "This was not pressed on our own page.")

    def use_it():
        with transaction.as_caller(SIGNING_IN) as base:
            if not base.execute("SELECT core_use_once(%s, to_timestamp(%s))", (key, link["until"]))[0][0]: raise _used()
    return logins.let_in(host, _with_what_was_begun(host, request, _proved(link["address"])), use_it)


COOKIE = "again"
GOES_ON = 3600              # seconds: so long somebody may take to get a new link and still come back to the page they were on


def _with_what_was_begun(host, request, proved):
    """Whoever was asked to sign in again goes on where they were. Somebody else who signs in at this browser does not, and ends it."""
    closed = host.cookie_of(request, COOKIE)
    if not closed: return proved
    proved, kept = proved._replace(cookies=(host.no_cookie(COOKIE),)), encrypted.decrypt(closed, host.key_for(COOKIE))
    asked_by = logins.from_kept(kept["asked_by"]) if kept else None
    if asked_by is None or asked_by.address != proved.address or logins.is_over(host, asked_by): return proved
    return proved._replace(why="again", to=kept["to"], asked_by=asked_by)


def _proved(address):
    """Whoever made the link says that the address is theirs.
    `again`: somebody who has the machine gave them this link just now, and it opens once."""
    return Proved("link", "link", address, address, True, None, None, None, True, int(outside.outside().clock()), "signin", "/", {}, None)


def _used(): return Refusal(410, "used_or_late", "This link was used already. Ask for a new one.")
