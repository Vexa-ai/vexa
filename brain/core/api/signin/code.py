"""Another device: a code on it, a "yes" where one is signed in already.

The code alone gives nothing. Only the browser that showed it holds the cookie that goes with it, and only after somebody who signed in
themselves typed the code and said yes. The database keeps the code by a hash, for some minutes; who said yes lies in it closed.
"""

import datetime
import hashlib
import hmac
import html
import re

from core.api.keys import encrypted
from core.api.nodes.settings import value_of
from core.api.request import outside, transaction
from core.api.request.a_minute import place_of, too_often
from core.api.request.forms import SIGNING_IN, Page, Request
from core.api.request.refusal import Refusal
from core.api.signin import login as logins
from core.api.signin import look, pressed
from core.api.signin.forms import In, Login
from core.api.signin.host import Host, form_of, one, own_path
from core.api.signin.look import page


def start_code(host: Host, request: Request, to: str) -> dict:
    """Shows a code. It writes a row for somebody nobody knows, so they are counted by the place they ask from."""
    host.only_from_here(request)
    if not own_path(to): raise Refusal(400, "bad_address", "One can go on only to a page of this Brain.")
    too_often("code", place_of(request.came_from), value_of("codes_a_minute"))
    too_often("codes in all", "all", value_of("codes_in_all_a_minute"))
    code = "".join(LETTERS[byte % len(LETTERS)] for byte in outside.outside().chance(8))        # 32 letters, so each is as likely
    until = int(outside.outside().clock()) + value_of("code_minutes") * 60
    with transaction.as_caller(SIGNING_IN) as base:
        if not base.execute("SELECT core_save_code(%s, to_timestamp(%s), '{}')", (_key(host, code), until))[0][0]:
            raise Refusal(503, "busy", "Ask for a code once more.")     # somebody else has this very one now
    closed = encrypted.encrypt({"key": _key(host, code), "to": to}, host.key_for(COOKIE), until)
    return {"code": _shown(code), "until": until, "cookies": (host.cookie(COOKIE, closed, value_of("code_minutes") * 60),)}


def look_at_code(host: Host, login: Login, code: str) -> dict:
    """What happens if I say yes: the other device is signed in as me, and may stay so for as long as `until`."""
    too_often("look at a code", login.account, value_of("code_tries_a_minute"))
    letters = re.sub(r"[\s-]", "", str(code)).upper()
    if not re.fullmatch("[%s]{8}" % LETTERS, letters): raise _no_such_code()
    with transaction.as_caller(SIGNING_IN) as base: rows = base.execute("SELECT approved, used FROM core_look_at_code(%s)", (_key(host, letters),))
    if not rows or rows[0].used: raise _no_such_code()
    return {"code": _shown(letters), "address": login.address, "until": login.until, "approved": rows[0].approved}


def approve_code(host: Host, login: Login, code: str) -> dict:
    """Says yes. Whoever was let in by a code themselves does not come here (server/addresses.py)."""
    seen = look_at_code(host, login, code)
    said = {"approved": encrypted.encrypt({"login": logins.to_keep(login)}, host.key_for("approved code"), login.until)}
    with transaction.as_caller(SIGNING_IN) as base:
        if not base.execute("SELECT core_approve_code(%s, %s, %s)", (_key(host, seen["code"].replace("-", "")), login.account, said))[0][0]:
            raise _approved_before()
        until = datetime.datetime.fromtimestamp(seen["until"], datetime.UTC).isoformat()
        base.execute("SELECT core_note_login(%s, %s)", (login.account, {"did": "code_approved", "until": until}))
    return {**seen, "approved": True}


def wait_for_code(host: Host, request: Request) -> dict | In:
    """The new device waits and is let in. It asks every few seconds: `waiting`, `over`, or it is in, once."""
    kept = encrypted.decrypt(host.cookie_of(request, COOKIE), host.key_for(COOKIE))
    if not kept: return {"state": "over"}
    with transaction.as_caller(SIGNING_IN) as base:
        rows = base.execute("SELECT approved FROM core_look_at_code(%s)", (kept["key"],))
        if rows and not rows[0].approved: return {"state": "waiting"}
        used = base.execute("SELECT said FROM core_use_code(%s)", (kept["key"],)) if rows else []
    said = encrypted.decrypt(used[0].said["approved"], host.key_for("approved code")) if used else None
    if not said: return {"state": "over"}
    approved = logins.from_kept(said["login"])
    if approved is None or logins.is_over(host, approved): return {"state": "over"}         # they signed out between their yes and now
    login, cookie = logins.begun_by_code(host, approved)
    return In(login, (cookie, host.no_cookie(COOKIE)), False, kept["to"])


def approve_page(host: Host, request: Request) -> Page:
    """Both as plain pages, at /approve. It is never filled in from its own address: a link that somebody sent must not bring the code along."""
    login = logins.account_of_login(host, request)
    if login is None: raise Refusal(401, "sign_in", "Sign in.")
    if request.method == "GET": return page(TITLE, TYPE_IT % "")
    form = form_of(request)
    try:
        if pressed.FIELD in form:       # core_use_once is not asked here: the code itself says yes to one approval and no more
            seen = approve_code(host, login, pressed.pressed_here(host, request, DOOR).what["code"])
            return page(TITLE, "<p><b class=good>Done.</b> The browser that shows this code is now signed in as <b>%s</b>.</p>" % html.escape(seen["address"]))
        seen = look_at_code(host, login, one(form, "code") or "")
        if seen["approved"]: raise _approved_before()
    except Refusal as no:
        if no.why not in ("no_such_code", "already_approved", "too_often"): raise
        return page(TITLE, TYPE_IT % ("<p class=no role=alert>%s</p>" % html.escape(no.say)))._replace(status=no.status)
    until = int(outside.outside().clock()) + value_of("code_minutes") * 60
    last = look.day(datetime.datetime.fromtimestamp(seen["until"], datetime.UTC))
    return page(TITLE, SAY_YES % (seen["code"], html.escape(seen["address"]), last, pressed.form_field(host, login, DOOR, {"code": seen["code"]}, until)))


LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"    # without 0 and O, 1 and I: it is read off one screen and typed on another
COOKIE = "code"
DOOR = "approve"

TITLE = "Sign in another browser"
TYPE_IT = """<p>Type the code the other browser shows. Do not use a code that somebody sent you.</p>%s
<form method=post><input name=code required autocomplete=off autocapitalize=characters spellcheck=false placeholder=XXXX-XXXX aria-label=Code>
<p class=do><button>Go on</button></p></form>"""
SAY_YES = """<p class=code>%s</p>
<p>The browser that shows this code will be signed in as <b>%s</b>. It can then do what you can, until %s at the latest, or until you sign out here.</p>
<p><b>Say yes only if that browser is in front of you and shows this code now.</b> This page cannot see it. If somebody sent you the code, or asked you to
approve it, do not.</p>
<form method=post>%s<p class=do><button class=go>Yes, sign it in</button><a href=/approve>No</a></p></form>"""


def _shown(code): return code[:4] + "-" + code[4:]


def _key(host, code):
    """A code is short enough to try them all, so its hash is made with a key: whoever reads the table learns no code from it."""
    return hmac.new(host.key.in_use, ("%s code %s" % (host.name, code)).encode(), hashlib.sha256).hexdigest()


def _approved_before(): return Refusal(409, "already_approved", "This code was already approved.")


def _no_such_code(): return Refusal(404, "no_such_code", "There is no such code. A code is 8 letters and digits, like ABCD-EF23.")
