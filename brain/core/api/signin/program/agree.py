"""The person says yes.

A program sends them here. They sign in again, see who asks and where its key will go, and choose what it gets. Nothing is given before
they press, and nothing that gives it more is chosen for them when the page opens.
"""

import hashlib
import html
import re
import urllib.parse
from typing import NamedTuple

from core.api.keys import encrypted
from core.api.nodes import find, whoami
from core.api.nodes.settings import value_of
from core.api.request import outside, transaction
from core.api.request.forms import Caller, Page, Request, Sent
from core.api.request.refusal import Refusal
from core.api.signin import admit, pressed, provider, round_trip
from core.api.signin.forms import Login
from core.api.signin.host import Host, form_of, one
from core.api.signin.look import BY_A_LINK, page, rows
from core.api.signin.program import register


class Given(NamedTuple):
    """What the person chose. Every program says all three, so none of them is ever a guess."""
    right: str | None               # the word as it was said: how far a program may go, the database says
    groups: list[str] | str         # ids, or "all": wherever I am let in, later too
    connections: list[str]


def ask_person(host: Host, asked: dict[str, str], login: Login | None, group: str | None = None) -> Page | Sent:
    """A page: who asks, and what it will get. Whoever did not sign in again just now does that first, and comes back here.
    group: into which one this browser wrote last.

    What is wrong with the program or with where it wants its key is said to the person, and never sent on: that address may be anybody's."""
    program, address = register.way_back(host, asked.get("client_id"), asked.get("redirect_uri"))
    wrong = _wrong(host, asked)
    if wrong: return _back(host, address, asked, error=wrong[0], error_description=wrong[1])
    if not pressed.signed_in_again(login): return _sign_in_first(host, asked, login)
    what = {"program": program.id, "name": program.name, "address": address, "look": asked.get("scope") == "look",
            "challenge": asked["code_challenge"], "state": asked.get("state")}
    return _page(host, program, what, login, group)


def agreed(host: Host, request: Request) -> Sent:
    """The person pressed yes: the program gets an Account of its own, one for each person and program, with the Rights they chose, and a
    code for one use. That Account keeps no Group, cannot be signed in to, and goes with the person.

    An installer only looks, as the person: it gets no Account and no Rights."""
    press = pressed.pressed_here(host, request, DOOR)
    login, what, form = press.login, press.what, form_of(request)
    if one(form, "answer") != "yes": return _back(host, what["address"], what, error="access_denied", error_description="the person said no")

    register.way_back(host, what["program"], what["address"])   # it, or a Keeper, may say something else by now than when the page was drawn

    all_, groups = one(form, "all") == "yes", form.get("in_group", [])
    if all_ and groups: raise Refusal(400, "invalid", "You chose all you have, and single Groups too. Nothing was given. Go back and choose one of the two.")
    given = Given(one(form, "right"), "all" if all_ else groups, form.get("connection", []))
    kept = admit.kept_way(login.account, login.way)
    if kept is None: raise Refusal(401, "sign_in", "Sign in.")
    with transaction.as_caller(Caller(login.account, "browser", fresh=pressed.signed_in_again(login))) as base:
        base.execute("SELECT core_sign_in_first('let_program_in')")             # for one that only looks nothing else asks it
        if not base.execute("SELECT core_use_once(%s, %s)", (press.once, press.until))[0][0]:
            raise Refusal(409, "already_done", "This was pressed already.")
        account = None if what["look"] else _let_in(base, login.account, what, given, kept.key)
        if account and one(form, "group"): base.execute("SELECT core_program_works_in(%s, %s, %s)", (login.account, account, one(form, "group")))
    now = int(outside.outside().clock())
    code = {"once": outside.outside().chance(32).hex(), "client": what["program"], "address": what["address"], "challenge": what["challenge"],
            "program": account, "person": login.account, "way": login.way._asdict(), "began": now, "until": now + CODE_HOLDS}
    return _back(host, what["address"], what, code=encrypted.encrypt(code, host.key_for("code of a program"), code["until"]))


CODE_HOLDS = 120            # seconds: the program takes its key at once
MOST_SHOWN = 200            # Connections: more nobody reads, and the page says that there are more
DOOR = "program"
SIGNED_IN = "signed_in_here"    # stands in what was asked, once somebody was sent to sign in for it


def _wrong(host, asked):
    """What the program itself did wrong: the word of OAuth for it, and a sentence. None: nothing."""
    if asked.get("response_type") != "code": return "unsupported_response_type", "response_type: code"
    if asked.get("code_challenge_method") != "S256" or not re.fullmatch(r"[A-Za-z0-9_-]{43}", asked.get("code_challenge", "")):
        return "invalid_request", "code_challenge with S256 is needed"
    if asked.get("resource", register.resource(host)).rstrip("/") != register.resource(host): return "invalid_target", "resource: " + register.resource(host)
    if asked.get("scope", "brain") != "look" and "brain" not in asked.get("scope", "brain").split(): return "invalid_scope", "scope: brain, or look alone"      # many ask for all they read of, and get brain
    if len(asked.get("state", "")) > 512: return "invalid_request", "state: at most 512 signs"
    return None


def _sign_in_first(host, asked, login):
    """Only a trusted service can be asked for it. Whoever comes back and still did not prove themselves anew is not sent there for ever."""
    services = [offered["id"] for offered in provider.providers(host) if provider.service_of(host, offered["id"]).trusted]
    if not services: return page("Sign in", BY_A_LINK)
    if SIGNED_IN in asked: raise Refusal(403, "sign_in_again", "Sign in again, and then begin again from the program.")
    asked = {name: asked[name] for name in ASKED if name in asked}
    return round_trip.send_to(host, services[0], {"why": "program", "to": "/", "keep": {**asked, SIGNED_IN: "yes"}, "login": login})


ASKED = ("client_id", "redirect_uri", "response_type", "code_challenge", "code_challenge_method", "scope", "resource", "state")


def _let_in(base, person, what, given, way):
    """A program is known by its id. Two that only call themselves the same are two. It goes with the way in the person came by."""
    key = hashlib.sha256(("program\0" + what["program"]).encode()).hexdigest()
    said = person, key, what["name"], _host_of(what["address"]), given._asdict(), way
    try: return base.execute("SELECT core_let_program(%s, %s, %s, %s, %s, %s)", said)[0][0]
    except Refusal as no: raise Refusal(403, "not_yours", "You can give only what you have yourself.") if no.why == "not_found" else no


def _back(host, address, asked, **said):
    """On to the program, with what it needs to know which of its questions this answers, and who answered (RFC 9207)."""
    said |= {"state": asked.get("state"), "iss": register.issuer(host)}
    return Sent(address + ("&" if "?" in address else "?") + urllib.parse.urlencode({name: value for name, value in said.items() if value is not None}))


def _host_of(address):
    """The host; of an address with a scheme of its own only that, such as `notes:`, for whichever program opens it here gets the key."""
    parts = urllib.parse.urlsplit(address)
    return parts.netloc if parts.scheme in ("http", "https") else parts.scheme + ":"


# ---- the page

def _page(host, program, what, login, group):
    where = _host_of(what["address"])
    if not what["address"].startswith("https://"): where = "a program on this computer (%s)" % where
    who = [("Asks", ("\u201c%s\u201d" % program.name if program.name else "it gives no name") + ". It says so itself, and nobody has checked it"),
           *([("Described at", program.described_at)] if program.described_at else []),
           ("Its key goes to", where), ("You are", login.address), ("This Brain", _host_of(host.origin))]
    until = int(outside.outside().clock()) + value_of("connect_minutes") * 60        # a page left open for longer is asked for anew
    return page("Let this program in?", "%s%s<form method=post action=/api/oauth/consent>%s%s%s</form>" % (
        rows(who), "<p><b>Say yes only if you began this yourself, just now, in that program.</b></p>",
        pressed.form_field(host, login, DOOR, what, until),
        LOOKS if what["look"] else _choice(Caller(login.account, "browser"), group),
        "<p class=do><button class=go name=answer value=yes>Let it in</button><button name=answer value=no formnovalidate>No</button></p>"), leads_on=True)


LOOKS = "<p>It will see what an install would change, in every Group you keep. It can write nothing, and its key is over in an hour.</p>"


def _choice(person, group):
    """What it may get, of what this person has: all of it, or what they tick. A box without a tick gives nothing."""
    connections, me = _connections(person), whoami.who_am_i(person)
    return ("<h2>What it gets</h2><p class=quiet>Never more than you may yourself. Nothing is chosen yet.</p>"
            + _radio("all", "yes", "All I have, and all I will have")
            + _radio("all", "no", "Only the Groups I tick here") + "".join(_box("in_group", group["id"], _title(group)) for group in me["groups"])
            + "<h2>How far it goes</h2>"
            + _how_far(person)
            + ("<h2>Connections</h2><p class=quiet>It may use those you tick.</p>" + connections if connections else "")
            + _where_it_writes(me, group))


HOW_FAR = (("see", "It only sees what it gets"), ("change", "It may also change what it gets, and take jobs of mine"), ("keep", "It may also let others in, where I may"))


def _how_far(person):
    """As far as the key of a program goes, and no further: the rules say it. None stands chosen."""
    with transaction.as_caller(person) as base: most = dict(base.execute("SELECT key, at_most FROM core_keys()"))["program"]
    return "".join(_radio("right", word, says) for word, says in HOW_FAR[:most])


def _where_it_writes(me, last):
    """In which Group, when it says none. In one, nothing is asked; in several, the one worked in last is chosen, else the first, as in the browser."""
    groups = [group for group in me["groups"] if group["id"] in me["works_in"]]
    if len(groups) < 2: return "".join("<input type=hidden name=group value='%s'>" % group["id"] for group in groups)
    chosen = last if last in me["works_in"] else groups[0]["id"]
    return "<h2>The Group it writes into</h2><p class=quiet>Unless it is told another one. You can change this in your Settings.</p>" + "".join(
        _radio("group", group["id"], _title(group), chosen=group["id"] == chosen) for group in groups)


def _connections(person):
    found = find.find(person, kind="Connection", fields=["name", "title", "service", "provider"], most=MOST_SHOWN)
    more = "<p class=quiet>You have more than these, and they are not shown here.</p>" if "next" in found else ""
    return "".join(_box("connection", node["id"], _title(node)) for node in found["nodes"]) + more


def _title(node):
    body = node.get("body") or {}
    return str(node.get("name") or body.get("name") or body.get("title") or body.get("service") or body.get("provider") or node["id"])


def _box(name, value, says): return _one_of("checkbox", name, value, says)


def _radio(name, value, says, chosen=False):
    """One out of several. Where none stands chosen the browser sends no yes until they choose."""
    return _one_of("radio required", name, value, says, chosen)


def _one_of(type, name, value, says, checked=False):
    return "<label><input type=%s name=%s value='%s'%s> %s</label>" % (type, name, html.escape(value), " checked" if checked else "", html.escape(says))
