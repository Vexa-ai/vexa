"""The sign-in of the person who installs: a new one through the browser, and the kept one, renewed when it runs out.

It is the brain's own OAuth, as an app on this machine uses it: a public client, a code caught on a loopback port, PKCE S256. No token
is ever printed.
"""
import base64
import hashlib
import json
import secrets
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

from . import stored, transport
from .request import posts_only_to, same_origin
from .request import brief, tell

LONGEST = 300              # seconds a person has to sign in


def sign_in(address=None, browser=webbrowser, timeout=LONGEST):
    """Signs in through the browser and keeps the sign-in; answers the brain's address. Every address it posts to must be the brain's
    own."""
    origin = stored.brain_origin(address)
    try:
        register(origin, browser.open, timeout)
    except transport.NotSent as error:
        raise SystemExit("the sign-in to %s stopped: %s" % (origin, error)) from None
    return origin


class SignedIn:
    """The kept sign-in, held from its first use on, so that everything one run asks is asked by one person. Its token is renewed only
    while that same sign-in is the one kept: each sign-in registers a client of its own, and so is known by its client_id."""

    def __init__(self, origin):
        self.origin, self.held = origin, None
        self.first = threading.Lock()                   # requests side by side take the one sign-in the first of them reads

    def token(self, renew=False):
        """The access token while it lasts; else, or when the brain said 401 to it, a new one from the refresh token"""
        with self.first:
            if self.held is None:
                self.held = kept(self.origin)
        if not renew and lasts(self.held):
            return self.held["access_token"]
        stale = self.held.get("access_token")
        try:
            with stored.renewing(self.origin):          # the refresh token turns on each use: one renewal, the rest take its token
                now = kept(self.origin)
                if now.get("client_id") != self.held.get("client_id"):
                    raise SystemExit("somebody signed in to %s anew since this command began, and it goes on as nobody else: run it again" % self.origin)
                self.held = now if lasts(now) and (not renew or now["access_token"] != stale) else renewed(self.origin, now)
        except OSError as error:                        # the lock beside the sign-in
            raise SystemExit("the sign-in to %s could not be renewed (%s)" % (self.origin, error)) from None
        return self.held["access_token"]


def kept(origin):
    """The sign-in kept for a brain, when it is that brain's"""
    store = stored.load_store(origin)
    if not store:
        raise SystemExit("not signed in to %s: run `python3 -m pkg signin --brain %s`" % (origin, origin))
    names = store.get("origin")                         # a file may keep none: then it is the origin the file is named for
    if names and not same_origin(names, origin):
        raise SystemExit("the sign-in kept for %s names another origin, %s: nothing was sent. Sign in again: "
                         "`python3 -m pkg signin --brain %s`" % (origin, names, origin))
    return store


def lasts(store):
    return bool(store.get("access_token")) and store.get("expires", 0) > time.time()


def renewed(origin, store):
    """The sign-in with a new token. Whatever goes wrong ends here: with no token, the request it is for is not sent."""
    endpoint = posts_only_to(origin, store.get("token_endpoint"), "token endpoint")
    try:
        status, _, body = transport.http("POST", endpoint, {
            "grant_type": "refresh_token", "refresh_token": store["refresh_token"], "client_id": store["client_id"],
            "resource": origin + "/mcp"}, form=True)
        if status != 200:
            raise SystemExit("the sign-in to %s has ended (%s): run signin again" % (origin, why_not(status, body)))
        tokens = json.loads(body)
        store = dict(store, access_token=tokens["access_token"], refresh_token=tokens.get("refresh_token", store["refresh_token"]),
                     expires=int(time.time()) + int(tokens.get("expires_in", 3600)) - 60)
        stored.save_store(origin, store)
    except (OSError, transport.Deadline, transport.Unparsed, transport.NotSent) as error:
        raise SystemExit("the sign-in to %s could not be renewed (%s): run it again" % (origin, brief(error))) from None
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        raise SystemExit("the sign-in to %s could not be renewed, its answer or what is kept lacks a part: run signin again" % origin) from None
    return store


def why_not(status, body):
    """The brain's own words for a refusal, or its status: an answer of a front, a redirect too, has no such words"""
    try:
        return brief(json.loads(body)["error_description"])
    except (ValueError, KeyError, TypeError):
        return status


def register(origin, open_browser, timeout):
    """Register a client, open the browser on the brain's sign-in, catch the code on a loopback port, trade it for tokens."""
    status, _, body = transport.http("GET", origin + "/.well-known/oauth-authorization-server/api/oauth")
    if status != 200:
        raise SystemExit("this brain offers no MCP sign-in (%s on its authorization-server metadata)" % status)
    endpoints = answer_of(origin, body, "authorization-server metadata")
    for name in ("token_endpoint", "registration_endpoint", "authorization_endpoint"):
        posts_only_to(origin, endpoints.get(name), name.replace("_", " "))

    answer = {}
    catcher = HTTPServer(("127.0.0.1", 0), callback_handler(answer))
    redirect = "http://127.0.0.1:%d/callback" % catcher.server_port
    status, _, body = transport.http("POST", endpoints["registration_endpoint"], {
        "redirect_uris": [redirect], "client_name": "pkg", "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"]})
    if status != 201:
        raise SystemExit("registration refused: %s %s" % (status, body[:200].decode(errors="replace")))
    client_id = answer_of(origin, body, "registration answer", "client_id")["client_id"]

    verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(24)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    url = endpoints["authorization_endpoint"] + "?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": redirect, "state": state, "resource": origin + "/mcp",
        "code_challenge": challenge, "code_challenge_method": "S256", "scope": "brain"})
    waiting = threading.Thread(target=lambda: [catcher.handle_request() for _ in range(5) if not answer], daemon=True)
    waiting.start()
    tell("Sign in to %s in the browser." % origin, file=sys.stderr)
    open_browser(url)
    waiting.join(timeout)
    catcher.server_close()

    if not answer:
        raise SystemExit("no sign-in came back within %d s" % timeout)
    if answer.get("state") != state:
        raise SystemExit("the sign-in came back with another state: refused")
    if "code" not in answer:
        raise SystemExit("sign-in refused: %s" % (answer.get("error_description") or answer.get("error")))
    status, _, body = transport.http("POST", endpoints["token_endpoint"], {
        "grant_type": "authorization_code", "code": answer["code"], "client_id": client_id, "redirect_uri": redirect,
        "code_verifier": verifier, "resource": origin + "/mcp"}, form=True)
    if status != 200:
        raise SystemExit("token exchange refused: %s" % why_not(status, body))
    tokens = answer_of(origin, body, "token answer", "refresh_token", "access_token")
    try:
        expires = int(time.time()) + int(tokens.get("expires_in", 3600)) - 60
    except (ValueError, TypeError, OverflowError):
        raise SystemExit("the sign-in to %s stopped: the brain's token answer says no lifetime it can be kept for" % origin) from None
    stored.save_store(origin, {"client_id": client_id, "token_endpoint": endpoints["token_endpoint"],
                               "refresh_token": tokens["refresh_token"], "access_token": tokens["access_token"], "expires": expires})


def answer_of(origin, body, what, *fields):
    """An answer of the sign-in as JSON, with these text fields; else the sign-in stops, saying which answer it was"""
    try:
        answer = json.loads(body)
    except ValueError:
        answer = None
    if not isinstance(answer, dict) or any(not isinstance(answer.get(field), str) for field in fields):
        raise SystemExit("the sign-in to %s stopped: the brain's %s lacks a part, or is no such answer at all" % (origin, what))
    return answer


def callback_handler(answer):
    """The loopback page the browser is sent back to: it keeps the code and says the person may close the tab"""
    class Callback(BaseHTTPRequestHandler):
        def do_GET(self):
            parts = urllib.parse.urlsplit(self.path)
            if parts.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            answer.update({k: v[0] for k, v in urllib.parse.parse_qs(parts.query).items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<!doctype html><meta charset=utf-8><title>Signed in</title><p>Signed in. You can close this tab.</p>")

        def log_message(self, *args):
            pass
    return Callback
