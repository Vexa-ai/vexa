"""What goes out: whatever a function gave, as status, headers and body."""

import gzip
import html
import itertools
import json
import re
import urllib.parse
from typing import Any, NamedTuple

from core.api.request import outside, refusal
from core.api.request.forms import Page, Request, Sent
from core.api.request.refusal import Refusal
from core.api.signin.host import own_path
from core.api.signin.look import page as plain_page

ORIGIN = {"main": "panel_origin", "confirm": "confirm_origin"}      # the Setting that says where people open it
JSON, STREAM = "application/json", "text/event-stream"
FAULT = Refusal(500, *refusal.FAULT)

# A long text goes out compressed to whoever takes it so: a Node of 1 MB is some 170 kB. Pictures and fonts are compressed already.
LONG_TEXT, TEXT = 8192, re.compile(r"(application/(json|javascript|xml)|text/|image/svg\+xml)", re.I)

# Programs that run in a page of another site read these too. No login counts there, so nothing of a person can be read by it.
FOR_EVERY_PAGE = re.compile(r"/api/oauth/|/\.well-known/oauth-")


class Reply(NamedTuple):
    status: int
    headers: list[tuple[str, str]]
    body: Any                       # bytes, or an iterator of bytes


def said(what: Any, status: int = 200, headers: dict | None = None, cookies: tuple = ()) -> Page:
    """A dict or a list, as JSON. What has no form there, such as a time, is a fault of whoever gave it."""
    return Page(json.dumps(what).encode(), JSON, status, headers, tuple(cookies))


def as_page(given: Any) -> Any:
    """A dict or a list is JSON, and 202 when it waits for a person's yes. A Page and a Sent stay what they are; None: the answer is open already."""
    if isinstance(given, (dict, list)): return said(given, 202 if isinstance(given, dict) and {"waits", "confirm"} <= given.keys() else 200)
    return given


def lines_or_file(given):
    """Of a file the first piece says what it is, and the others are its bytes."""
    given = iter(given)
    first = next(given, None)
    if first is None or "mark" in first: return Page(_as_events(first, given), STREAM)
    headers = {"Accept-Ranges": "bytes", "Content-Security-Policy": "sandbox", "Content-Length": first["length"] and str(first["length"]), "Content-Range": first["range"]}
    return Page(given, first["type"], first["status"], {name: value for name, value in headers.items() if value})


def _as_events(first, rest):
    """A line of the service unchanged, its mark as the id. None: it is quiet there. Then a word goes out that no browser shows, so that all in between keep
    the connection, and one that is gone is noticed."""
    for one_line in itertools.chain([first], rest): yield _event(one_line) if one_line else b": quiet\n\n"


def _event(given):
    """A break in a line would end the event, so each part has its own `data`."""
    return ("id: %d\n%s\n" % (given["mark"], "".join("data: %s\n" % part for part in given["line"].splitlines() or [""]))).encode()


def refused(request: Request, no: Refusal) -> Page:
    """In the words of request/refusal.py; to a person who opened the address, as a page. Programs at the addresses of OAuth read the words of OAuth."""
    if _opened(request): return plain_page("This did not work", "<p>%s</p>%s" % (html.escape(no.answer()["error"]), _leads_on(request, no)))._replace(status=no.status)
    if request.path.startswith("/api/oauth/"):
        return said({"error": "temporarily_unavailable" if no.status == 503 else no.why, "error_description": no.say}, no.status)
    headers = {}
    if no.status == 401 and request.site == "main":      # so a program finds out where its person lets it in
        headers["WWW-Authenticate"] = 'Bearer resource_metadata="%s/.well-known/oauth-protected-resource"' % outside.outside().settings["panel_origin"]
    if no.status in (429, 503): headers["Retry-After"] = str(no.again)
    return said(no.answer(), no.status, headers)


def _leads_on(request, no):
    """One link under a no. After a press, to the page it was pressed on; when it may go in a moment, to the same address; else to the first page. On a
    published host there is none: whoever reads there has nothing to do with the rest of the Brain."""
    settings = outside.outside().settings
    if request.site not in ("main", "confirm"): return ""
    here = urllib.parse.urlsplit(request.headers.get("referer", ""))
    before = here.path + ("?" + here.query if here.query else "")
    if request.method != "GET" and "%s://%s" % (here.scheme, here.netloc) == settings[ORIGIN[request.site]] and own_path(before): to, says = before, "Open the page again"
    elif request.method == "GET" and no.status in (429, 503) and own_path(address_of(request)): to, says = address_of(request), "Try again"
    else: to, says = settings["panel_origin"] + "/", "Go on"
    return "<p class=do><a href='%s'>%s</a></p>" % (html.escape(to, quote=True), says)


def address_of(request: Request) -> str: return request.path + ("?" + urllib.parse.urlencode(request.query, doseq=True) if request.query else "")


def _opened(request):
    """By a person in a browser, and not by the script of a page or by a program. An older browser says only what it takes."""
    how = request.headers.get("sec-fetch-mode")
    return how == "navigate" if how else "text/html" in request.headers.get("accept", "")


def reply(request: Request, page: Page | Sent) -> Reply:
    """The answer as it is sent."""
    if isinstance(page, Sent): page = Page(b"", "text/plain", 303, {"Location": page.to}, page.cookies)
    headers = {"X-Request-Id": request.number, "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store", **(page.headers or {})}
    if FOR_EVERY_PAGE.match(request.path): headers["Access-Control-Allow-Origin"] = "*"
    body, whole = page.body, isinstance(page.body, bytes)
    if whole and len(body) >= LONG_TEXT and page.status == 200 and TEXT.match(page.type) and "gzip" in request.headers.get("accept-encoding", "").lower():
        body = gzip.compress(body, compresslevel=5, mtime=0)
        headers.update({"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
    if page.status not in (204, 304):                   # these two have no body to describe
        headers["Content-Type"] = page.type
        if whole: headers["Content-Length"] = str(len(body))
    if any(sign < " " for value in headers.values() for sign in value): raise ValueError("a header with an end of a line in it")
    return Reply(page.status, [*headers.items(), *(("Set-Cookie", cookie) for cookie in page.cookies)], body)
