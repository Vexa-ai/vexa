"""One request, without the connection it came on: a test gives it a Request.

    which address is it ──> who is asking, and may they come ──> the function ──> the answer
"""

from core.api.changes.wait import Waits
from core.api.request import fault, time_limit
from core.api.request.a_minute import place_of
from core.api.request.forms import Request
from core.api.request.refusal import Refusal
from core.api.server import addresses, answer, caller, to_sign_in

OF_STRANGERS = 8000                         # bytes of a request from whoever showed neither login nor key, at any address


def handle(request: Request, read=None, open=None, enter=None):
    """(the name of the function that was asked, for the log; its answer: a Page, a Sent, a Waits, or None when the answer is open and somebody else goes
    on with it). `enter(who)` is told who it is, as soon as that is known, and may refuse. `read(most, file)` gives the body, once it is known that
    one is wanted; file: it is one, and no JSON. `open()` gives an Open."""
    name, line = "nowhere", None
    try:
        time_limit.begin()
        time_limit.in_the_queue(time_limit.QUEUE_SECONDS)
        token = caller.token_of(request)
        line, parts = addresses.line_for(request, token is not None and token.kind == caller.BROKER)
        name = line.function.__name__
        asked = caller.caller_of(request, line.who, parts, token, open)
        known = asked.login or asked.token
        if enter: enter(asked.caller.account or place_of(request.came_from))
        if read: asked = asked._replace(request=request._replace(body=read(line.most_bytes if known else min(line.most_bytes, OF_STRANGERS), line.file)))
        if request.method != "GET": time_limit.in_the_queue(time_limit.queue_left(), first=True)
        given = line.function(asked)
        if isinstance(given, Waits): return name, given.then(lambda what: _as_page(what, asked), lambda no: _said_no(name, request, no))   # without the body
        return name, _as_page(given, asked)
    except Refusal as no: return name, _refused(request, line, no)
    except Exception as error:
        fault.say_fault(name, error, request.number)
        return name, answer.refused(request, answer.FAULT)


def _as_page(given, asked):
    """With the cookie of a login that was prolonged just now, and that of the Group they just worked in, before what the function sets itself: signed out
    stays signed out. Not with what others may keep a copy of."""
    page, login = answer.as_page(given), asked.login
    if page is None or login is None: return page
    if (getattr(page, "headers", None) or {}).get("Cache-Control", "no-store") != "no-store": return page
    return page._replace(cookies=(*([login.renewed] if login.renewed else []), *caller.group_kept(asked), *page.cookies))


def _refused(request, line, no):
    if no.why == "sign_in" and line and line.page and request.method == "GET":
        try: return to_sign_in.sign_in_first(caller.HOSTS[request.site], request)
        except Refusal as busy: no = busy
    return _said_no(line.function.__name__ if line else "nowhere", request, no)


def _said_no(name, request, no):
    """What broke on our side, or behind it, stands in the log: a 503 says to a person only to come again."""
    if no.status == 500 or no.status == 503 and no.__cause__: fault.say_fault(name, no, request.number)
    return answer.refused(request, no)
