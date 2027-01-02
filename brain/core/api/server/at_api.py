"""What a browser asks at /api, /connect and /approve, and what programs ask before they have a key: each is read here and handed to its door."""

import html

from core.api.connections import ask, broker_stream, connect, disconnect, prove
from core.api.connections import list as connection_list
from core.api.connections.why_not import page_after, page_of
from core.api.erase import ask as erase_ask
from core.api.nodes import end_account
from core.api.nodes.asked import id_of, whole
from core.api.request.forms import Page, Sent
from core.api.request.refusal import Refusal
from core.api.server.answer import lines_or_file, said
from core.api.server.arguments import body_of, invalid, need, query_of, start_of
from core.api.server.caller import GROUP, of_login
from core.api.server.to_sign_in import from_elsewhere, once_more, sign_in_page
from core.api.signin import code, credentials, link, login, pressed, provider, round_trip
from core.api.signin.host import form_of, one, own_path
from core.api.signin.login import account_of_login
from core.api.signin.look import page
from core.api.signin.program import agree, register, tokens

CONNECTING = "connecting"           # the cookie that says which browser left for a service. What it holds is closed, and says itself until when
CONNECTING_SECONDS = 3600           # an hour to sign in there; whoever left for less finds the time inside the cookie


# ---- signing in ---------------------------------------------------------------------------------------------------------------

def services(asked): return {"services": provider.providers(asked.host)}


def sign_in(asked):
    """* Off to the service. `to`: where to go on afterwards; `again`: the person proves that it is still them."""
    given = {**{name: values[0] for name, values in asked.request.query.items()}, **{name: values[0] for name, values in _form(asked).items()}}
    to = given.get("to") or "/"
    if asked.host.name == "confirm" and not to.startswith("/r/"): raise Refusal(400, "bad_address", "Open the link of what waits for your yes.")
    if asked.parts["service"] == "link":
        here = _login(asked)
        if provider.by_link(here.address if here else ""): return link.sign_in_again(asked.host, to, here)
    return round_trip.send_to(asked.host, asked.parts["service"], {"why": "again" if given.get("again") else "signin", "to": to, "keep": {}, "login": _login(asked)})


def came_back(asked):
    """* Back from a service: from a Connection, or from signing in. What follows is said by why they had left."""
    host, request = asked.host, asked.request
    if host.name == "main" and host.cookie_of(request, CONNECTING):
        here = of_login(asked, _login(asked))
        if here.login is None and from_elsewhere(request): return once_more(request)
        answered = _connection_came_back(here)
        if answered: return answered
    try: proved = round_trip.came_back(host, asked.parts["service"], request)
    except Refusal as no:
        if no.why not in ("start_again", "no_answer"): raise
        return _not_signed_in(asked, no)
    if proved.why == "add":
        credentials.add_signin(host, proved)
        return Sent(proved.to, proved.cookies)
    let_in = login.let_in(host, proved)
    cookies = tuple(let_in.cookies)
    if proved.why == "program":
        given = agree.ask_person(host, proved.keep, let_in.login)
        return given._replace(cookies=(*cookies, *given.cookies))
    first = connect.first_one(of_login(asked, let_in.login).caller, let_in.to) if let_in.new and host.name == "main" else None
    return _off_to_connect(host, first, cookies) if first else Sent(let_in.to, cookies)


def _not_signed_in(asked, no):
    """They said no there, came back twice, or the service is silent. Whoever is signed in all the same goes on; anybody else has one link to begin anew,
    for the page they wanted: this address is used up."""
    to = round_trip.wanted(asked.host, asked.request)
    if no.why == "start_again":
        if from_elsewhere(asked.request): return once_more(asked.request)       # only then it is seen whether they are signed in
        if _login(asked): return Sent(to)
    return page("Not signed in", "<p>%s</p><p class=do><a href='%s'>Sign in once more</a></p>" % (html.escape(no.say), html.escape(to, quote=True)))._replace(status=no.status)


def _connection_came_back(asked):
    """None: this answer is of no Connection."""
    host, query = asked.host, asked.request.query
    answer = {"keep": host.cookie_of(asked.request, CONNECTING), **{name: one(query, name) for name in ("state", "code", "error")}}
    given = connect.came_back(asked.caller, answer)
    return given and Sent(given["next"], (host.no_cookie(CONNECTING, "Lax"),))


def _off_to_connect(host, going, cookies=()):
    return Sent(going["go_to"], (*cookies, host.cookie(CONNECTING, going["keep"], CONNECTING_SECONDS, "Lax")))     # Lax: it must come back with the browser


def own_app_came_back(asked):
    """* Back from a service that a person reaches by an app of their own."""
    answered = _connection_came_back(asked)
    if answered is None: raise Refusal(403, "start_again", "Begin again from the page of the service.")
    return answered


def _login(asked): return account_of_login(asked.host, asked.request)


def sign_out(asked):
    cookies = tuple(login.sign_out(asked.host, asked.login))
    if asked.host.name == "confirm": return page("Signed out", "<p>You can close this page.</p>")._replace(cookies=cookies)
    return said({"signed_out": True}, cookies=cookies)


def one_more_way(asked):
    """* One more way to sign in, for somebody who is signed in."""
    fields = {name: values[0] for name, values in _form(asked).items()}
    service, = need(fields, "service")
    credentials.may_add(asked.caller)
    return round_trip.send_to(asked.host, service, {"why": "add", "to": fields.get("to") or "/", "keep": {}, "login": asked.login})


def my_ways_in(asked):
    """* By what one can sign in. A Keeper of the Brain may ask it of somebody else, by `account`."""
    return credentials.ways_in(asked.caller, query_of(asked, "account").get("account"))


def end_way_in(asked):
    """* One of them is no way in any more, and what came by it is signed out. Never the last."""
    fields = body_of(asked, "way account")
    credentials.end_signin(asked.caller, *need(fields, "way"), fields.get("account"))
    return {"ended": True}


def _form(asked): return form_of(asked.request) if asked.request.method == "POST" else {}


# ---- another device, and a link --------------------------------------------------------------------------------------------------

def start_code(asked):
    given = dict(code.start_code(asked.host, asked.request, body_of(asked, "to").get("to") or "/"))
    return said(given, cookies=given.pop("cookies"))


def wait_for_code(asked):
    given = code.wait_for_code(asked.host, asked.request)
    return given if isinstance(given, dict) else said({"state": "in", "to": given.to}, cookies=given.cookies)


def approve_page(asked):
    """* The code is typed, and then the person presses. There is no other way to say yes to it."""
    return code.approve_page(asked.host, asked.request)


def moved(asked):
    """* An address of before, in links that are out already: the page stands there without /panel. A question in the link is not taken along."""
    return Sent(asked.request.path.removeprefix("/panel"))


def open_link(asked):
    given = link.open_link(asked.host, asked.request)
    if isinstance(given, Page): return given
    if asked.host.name == "confirm" and given.to == "/": return page("You are signed in", "<p>Open what waits for your yes once more.</p>")._replace(cookies=tuple(given.cookies))
    return Sent(given.to, tuple(given.cookies))


# ---- the Account goes ----------------------------------------------------------------------------------------------------------

def erase_state(asked): return erase_ask.state(asked.caller)
def ask_erase(asked): return erase_ask.ask(asked.caller, **body_of(asked, "keepers"))
def take_erase_back(asked): return erase_ask.take_back(asked.caller)
def who_could_keep(asked): return end_account.who_could_keep(asked.caller, **query_of(asked, "person"))
def end_my_account(asked): return end_account.end(asked.caller, **body_of(asked, "person keepers"))


# ---- programs -----------------------------------------------------------------------------------------------------------------

def my_programs(asked): return tokens.programs_of(asked.caller)


def program_works_in(asked):
    """* In which Group a program of mine writes when it says none. null: it has to say."""
    said = body_of(asked, "program group")
    program, = need(said, "program")
    if "group" not in said: raise invalid("Say group: the id of a Group, or null.")
    program, group = id_of(program, "program"), None if said["group"] is None else id_of(said["group"], "group")
    tokens.works_in(asked.caller, program, group)
    return {"program": program, "group": group}


def end_program(asked):
    program, = need(query_of(asked, "program"), "program")
    tokens.revoke(asked.caller, program)
    return {"program": program, "ended": True}


def about_brain(asked): return register.describe(asked.host)
def register_program(asked): return said(register.register(asked.host, body_of(asked)), 201)


def ask_person(asked):
    """* A program wants in, and the person says yes or no. claude.ai sends them here from its own page: then who they are comes with the second request only."""
    if asked.login is None and from_elsewhere(asked.request): return once_more(asked.request)
    said = {name: values[0] for name, values in asked.request.query.items() if len(values) == 1}
    return agree.ask_person(asked.host, said, asked.login, asked.host.cookie_of(asked.request, GROUP))


def agreed(asked): return agree.agreed(asked.host, asked.request)
def give_tokens(asked): return tokens.give_tokens(asked.host, _once_each(asked))


def give_back_token(asked):
    """* A program gives back a key of its own. Whether there was one is not said."""
    tokens.give_back(asked.host, _once_each(asked))
    return {}


def _once_each(asked):
    fields = form_of(asked.request)
    if any(len(values) != 1 for values in fields.values()): raise Refusal(400, "invalid", "A field stands there twice.")
    return {name: values[0] for name, values in fields.items()}


# ---- other services of a person ------------------------------------------------------------------------------------------------

def my_connections(asked): return connection_list.connections(asked.caller, agreed=True)


def connect_page(asked):
    """* What the Brain will get from this service, and the button. `back`: the page of ours to go on to afterwards; `why`: it was tried, and did not work; `again`: they
    sign in again first. Whoever has to for a key is asked before they type it."""
    connection, (back, why, again) = asked.parts["id"], (one(asked.request.query, name) for name in ("back", "why", "again"))
    if again and not asked.caller.fresh: return _sign_in_again(asked, connection, back, "Then you can give a key or an app of yours.")
    try: return connect.page(asked.host, asked.login, asked.caller, connection, back, why)
    except Refusal as no:
        if no.why != "sign_in_again": raise
        return _sign_in_again(asked, connection, back, "This page takes a key or an app of yours, so first show that it is you.")


def connect_pressed(asked):
    """* The person said yes, and with it what they filled in."""
    yes, connection = pressed.pressed_here(asked.host, asked.request, "connect"), asked.parts["id"]
    if yes.what["connection"] != connection: raise Refusal(403, "not_pressed", "This is the page of another service. Open it again.")
    try: given = prove.prove(asked.caller, yes, prove.proof_in(asked.request))
    except Refusal as no:
        if no.why != "sign_in_again": raise
        return _sign_in_again(asked, connection, yes.what.get("back"), "Nothing was changed or kept. Sign in again, then fill the page in once more.")
    return _off_to_connect(asked.host, given) if given["state"] == "waiting" else Sent(page_after(connection, yes.what.get("back")))


def _sign_in_again(asked, connection, back, says):
    """There, and back to the page of this Connection."""
    return sign_in_page(asked.host, page_of(connection, back if own_path(back) else None), asked.login, says)


def end_connection(asked): return disconnect.disconnect(asked.caller, asked.parts["id"])


def ask_service(asked):
    fields = body_of(asked, "inputs number")
    return ask.ask(asked.caller, asked.parts["id"], asked.parts["name"], fields.get("inputs") or {}, *need(fields, "number"))


def ask_about(asked):
    """* What the owner of a Node lets those read who see it."""
    how = query_of(asked, "pick", values="after limit")
    return ask.ask_about(asked.caller, asked.parts["node"], asked.parts["name"], how)


def play_about(asked):
    """* What goes on there now: `pick` says where in the answer the lines are. Or a recording: which one, `file` says, and a player says from which byte by the
    header Range."""
    how = query_of(asked, "file pick", values="start")
    return lines_or_file(ask.play_about(asked.caller, asked.parts["node"], asked.parts["name"], start_of(asked, how), how.get("file"), how.get("pick")))


def stream(asked):
    """* Lines as they come, or a file. A browser that lost the connection goes on after the last mark it had."""
    how = query_of(asked, values="inputs start")
    mark = asked.request.headers.get("last-event-id", "")
    start = int(mark) if mark.isdecimal() else whole(how.get("start"), "start", 0, 2**53)
    return lines_or_file(broker_stream.stream_from(asked.caller, asked.parts["id"],
                                                   {"name": asked.parts["name"], "inputs": how.get("inputs") or {}, "start": start}))
