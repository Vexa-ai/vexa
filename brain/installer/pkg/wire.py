"""pkg.wire · the brain, reached over its own /mcp endpoint, as the person who signed in.

The idea in one paragraph
-------------------------
The install runs on the author's machine, and its bytes never pass through a model's tool-call text. This module is how it
reaches the brain. It signs in through the endpoint's own OAuth (a public client, a loopback redirect, PKCE S256), so it runs as
that person, with the same refusals as the Claude connector, and calls the same tools a model would: whoami, get_node, find and
batch. LiveBrain is what install.py reads (its B), each read made once, when the plan first needs it. write_batch sends the plan's
ops as ONE batch: all or none. No route, tool or contract is added.

The refresh token is kept in ~/.config/pkg/<host>.json (0600), with the origin it is for. No token is ever printed.

Which brain: brain_origin() is the one place every tool asks. --brain when given, else $VEXA_BRAIN, else the one brain this
store holds a sign-in for. There is no built-in default: with none of the three a tool stops and says how to set one.
"""
import base64
import concurrent.futures
import contextlib
import fcntl
import zlib
import hashlib
import json
import os
import re
import secrets
import sys
import threading
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

PROTOCOL = "2025-06-18"
USER_AGENT = "pkg-wire/1"
HOME = os.environ.get("VEXA_PKG_HOME") or os.path.join(os.path.expanduser("~"), ".config", "pkg")   # a second sign-in (another account) keeps its own store


SLOWEST = []         # [(seconds, core seconds, tool, shape)]: the slowest calls since the process began, the worst SLOW_KEEP


SLOW_KEEP = 6


def shape(arguments):
    """what a call asked, without its values: the kind and the field names of a find's condition, the argument names, a count of
    ids; never a value, an id or a key"""
    def names(x):
        return sorted({k for k, v in x.items() if k != "value" for k in [k] + names(v)}) if isinstance(x, dict) else \
            sorted({n for v in x for n in names(v)}) if isinstance(x, list) else []
    out = {"args": sorted(arguments)}
    if isinstance(arguments.get("kind"), str):
        out["kind"] = arguments["kind"][:60]
    if "where" in arguments:                       # predicate.v1: its leaves' paths and ops (record.<name>: schema, not data)
        def leaves(x):
            if isinstance(x, dict):
                return (["%s %s" % (x["path"], x.get("op"))] if isinstance(x.get("path"), str) and re.fullmatch(r"record(\.\w{1,64}){1,6}", x["path"])
                        else []) + [l for k, v in x.items() if k != "value" for l in leaves(v)]
            return [l for v in x for l in leaves(v)] if isinstance(x, list) else []
        out["where"] = (sorted(set(leaves(arguments["where"]))) or names(arguments["where"]))[:20]
    for k in ("ids", "desired"):
        if isinstance(arguments.get(k), list):
            out[k] = len(arguments[k])
    return out


SLOW_LOCK = threading.Lock()


BY = {}             # {"tool where": [calls, seconds]}: which pkg function made each call (where: the first frame outside wire.py,
                    # after the last wire function it went through); a call from a reader thread says "thread". Names only, no values


def caller_of():
    f, last = sys._getframe(2), None
    while f is not None and f.f_code.co_filename == __file__:
        last, f = f.f_code.co_name, f.f_back
    if f is None:
        return "thread" + ("<" + last if last else "")
    return "%s:%s%s" % (os.path.basename(f.f_code.co_filename), f.f_code.co_name, "<" + last if last else "")


def by_now(top=12):
    with SLOW_LOCK:
        return dict(sorted(((k, [v[0], round(v[1], 2)]) for k, v in BY.items()), key=lambda kv: -kv[1][1])[:top])


# Per-plan diagnostics only. Never persist arguments, identifiers or fingerprints.
_READ_KEYS = None
_READ_COUNTS = {}


def finish_reads():
    global _READ_KEYS
    with SLOW_LOCK:
        if _READ_KEYS is None:
            return None
        _READ_KEYS = None
        return {k: dict(v) for k, v in _READ_COUNTS.items()}


def transport_count(tool, **increments):
    if tool not in ("find", "get_nodes", "get_node", "walk"):
        return
    with SLOW_LOCK:
        if _READ_KEYS is not None:
            row = _READ_COUNTS.setdefault(tool + ".transport", {})
            for key, amount in increments.items():
                row[key] = row.get(key, 0) + amount


def count_read(tool, args):
    if _READ_KEYS is None or not isinstance(args, dict) or tool not in ("find", "get_nodes", "get_node", "walk"):
        return
    label = tool
    if tool == "get_nodes":
        label += ".kind" if args.get("fields") == "kind" else ".thin"
    stats = _READ_COUNTS.setdefault(label, dict(calls=0, repeats=0, pages=0, ids=0, repeated_ids=0))
    stats["calls"] += 1
    stats["pages"] += int(any(k in args for k in ("cursor", "facts_before", "links_after", "grants_after")))
    key = hashlib.sha256(json.dumps([tool, args], sort_keys=True, default=str).encode()).digest()
    stats["repeats"] += int(key in _READ_KEYS)
    _READ_KEYS.add(key)
    if tool == "get_nodes" and isinstance(args.get("ids"), str):
        for item in args["ids"].split(","):
            if item:
                key = (label, item)
                stats["ids"] += 1
                stats["repeated_ids"] += int(key in _READ_KEYS)
                _READ_KEYS.add(key)


def by_reset(measure=False):
    global _READ_KEYS
    with SLOW_LOCK:
        BY.clear()
        _READ_KEYS = set() if measure else None
        _READ_COUNTS.clear()


def slowest(tool, arguments, seconds, app, sql=None):
    where = "%s %s" % (tool, caller_of())
    with SLOW_LOCK:
        count_read(tool, arguments)
        b = BY.setdefault(where, [0, 0.0])
        b[0] += 1
        b[1] += seconds
        if len(SLOWEST) < SLOW_KEEP or seconds > SLOWEST[-1][0]:
            what = shape(arguments if isinstance(arguments, dict) else {})
            if sql:
                what["sql"] = sql[:5]                   # the core's slowest statements in this call, by name
            SLOWEST.append((round(seconds, 2), round(app, 2), tool, what))
            SLOWEST.sort(key=lambda x: -x[0])
            del SLOWEST[SLOW_KEEP:]


def slow_reset():
    with SLOW_LOCK:
        del SLOWEST[:]


def stmts_since(before):
    """the statements' [count, ms] since a copy of STMTS, the 10 slowest by time"""
    with SLOW_LOCK:
        d = {n: [v[0] - before.get(n, [0, 0.0])[0], round(v[1] - before.get(n, [0, 0.0])[1], 1)] for n, v in STMTS.items()}
    return dict(sorted(((n, v) for n, v in d.items() if v[0]), key=lambda kv: -kv[1][1])[:10])


def stmts_now():
    with SLOW_LOCK:
        return {n: list(v) for n, v in STMTS.items()}


def timed_now():
    with SLOW_LOCK:
        return {n: list(v) for n, v in TIMED.items()}


def timed_since(before):
    """the core's own timed parts (TIMED) as [count, ms] since a copy of TIMED, the 25 slowest by time"""
    with SLOW_LOCK:
        d = {n: [v[0] - before.get(n, [0, 0.0])[0], round(v[1] - before.get(n, [0, 0.0])[1], 2)] for n, v in TIMED.items()}
    return dict(sorted(((n, v) for n, v in d.items() if v[0]), key=lambda kv: -kv[1][1])[:25])


def slow_now():
    with SLOW_LOCK:
        return [list(x) for x in SLOWEST]


class Refused(Exception):
    """the brain's own refusal, unchanged: never retried around"""


# ── HTTP ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def origin_of(url, what="--brain"):
    """https://brain.example, or http on this machine only"""
    parts = urllib.parse.urlsplit(url.rstrip("/"))
    if parts.scheme not in ("https", "http") or not parts.netloc:
        raise SystemExit("%s is an origin such as https://brain.example" % what)
    if parts.scheme == "http" and parts.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("%s: https, or http on loopback" % what)
    return "%s://%s" % (parts.scheme, parts.netloc)


ENV = "VEXA_BRAIN"
UNSET = ("which brain? none is set: export %s=https://<your brain> (or pass --brain <origin>), or sign in once with "
         "`python3 -m pkg signin --brain <origin>`, which keeps that origin for every tool" % ENV)


def signed_in():
    """the origins this store holds a sign-in for: the one each store file names (older files: its token endpoint's, when that is
    the file's own host)"""
    found = set()
    for name in sorted(os.listdir(HOME)) if os.path.isdir(HOME) else ():
        if not name.endswith(".json"):
            continue
        try:
            store = json.load(open(os.path.join(HOME, name)))
            origin = store.get("origin")
            if not origin:
                parts = urllib.parse.urlsplit(store["token_endpoint"])
                origin = "%s://%s" % (parts.scheme, parts.netloc)
            origin = origin_of(origin)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, SystemExit):
            continue
        if os.path.basename(store_path(origin)) == name:
            found.add(origin)
    return sorted(found)


def brain_origin(given=None, env=None):
    """the brain a tool talks to: `given` (its --brain) when there is one, else $VEXA_BRAIN, else the origin kept with the one pkg
    sign-in on this machine (HOME). No built-in default: with none of them, or sign-ins to several brains, it stops and says how."""
    env = os.environ if env is None else env
    if given:
        return origin_of(given)
    if env.get(ENV):
        return origin_of(env[ENV], ENV)
    found = signed_in()
    if len(found) == 1:
        return found[0]
    if found:
        raise SystemExit("which brain? signed in to %s: export %s=<one of them> (or pass --brain <origin>)" % (", ".join(found), ENV))
    raise SystemExit(UNSET)


def http(method, url, body=None, headers=None, form=False, timeout=120, resend=None):
    # timeout: seconds, or one per try (READ_TIMEOUTS): a short first wait, the full one on a resend
    """(status, headers, bytes). Only the network is retried here: an HTTP answer is returned as it is (Mcp.rpc asks again on
    an edge's 520/522/524/525 or a body that does not parse, and only what is safe to repeat: repeatable()). resend: whether the
    request is safe to send again after it may have reached the server (default: a GET is); one that is not goes again only when
    it never connected"""
    resend = (method == "GET") if resend is None else resend
    headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip", **(headers or {})}   # the core gzips JSON past GZIP_MIN
    data = None
    if body is not None and form:
        data = urllib.parse.urlencode(body).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    tool = what_call(body.get("method"), body.get("params")) if isinstance(body, dict) and body.get("method") == "tools/call" and isinstance(body.get("params"), dict) else None
    transport_count(tool, rpc_attempts=1)
    for attempt in (1, 2, 3):
        wait = timeout[min(attempt, len(timeout)) - 1] if isinstance(timeout, (tuple, list)) else timeout
        try:
            transport_count(tool, http_attempts=1)
            started = time.monotonic()
            end = started + wait                # one deadline for the whole answer, not per read: a body that trickles
            with urllib.request.urlopen(request, timeout=wait) as response:   # in (16 Dec: a People write hung 20 min) ends
                transport_count(tool, headers_ms=round((time.monotonic() - started) * 1000), responses=1)
                return response.status, dict(response.headers), unzipped(response.headers, read_by(response, end, url))
        except urllib.error.HTTPError as e:
            transport_count(tool, headers_ms=round((time.monotonic() - started) * 1000), responses=1)
            return e.code, dict(e.headers), unzipped(e.headers, e.read())
        except (urllib.error.URLError, OSError, Deadline) as e:
            cause = getattr(e, "reason", e)
            label = "timeout" if isinstance(cause, (TimeoutError, Deadline)) else "network_error"
            transport_count(tool, **{label: 1})
            if attempt == 3 or not (resend or never_connected(e)):
                raise                                   # a write that may have reached the core is never sent twice from here
            transport_count(tool, network_retries=1, network_pause_s=2 * attempt)
            time.sleep(2 * attempt)


def app_seconds(headers):
    """the core's own time for a request, from its Server-Timing "app;dur=<ms>" (core/api/server.py); 0 when there is none"""
    timing = next((v for k, v in headers.items() if k.lower() == "server-timing"), "") or ""
    match = re.search(r"\bapp;dur=([0-9.]+)", timing)
    return float(match.group(1)) / 1000 if match else 0.0


def statements(headers):
    """[[name, count, ms]] of a core that names its statements in Server-Timing (asked with TIMING: core/api/server.py
    stmt_timing): "sql;desc="<name> x<count>";dur=<ms>". Names are identifiers only; anything else is not read"""
    timing = next((v for k, v in headers.items() if k.lower() == "server-timing"), "") or ""
    return [[n, int(c), float(d)] for n, c, d in re.findall(r'\bsql;desc="([a-z0-9_]{1,64}) x([0-9]{1,6})";dur=([0-9]{1,9}(?:\.[0-9]{1,3})?)(?=\s*(?:,|$))', timing)]


STMTS = {}           # statement name -> [count, ms]: what the core named of its time since the process began (statements)
TIMED = {}           # name -> [count, ms]: the parts the core timed itself since the process began (timings: each trigger on a link insert)


def timings(headers):
    """[[name, count, ms]] of the parts a core times itself (core step 91, asked with TIMING: core/api/server.py db_timing):
    "<name>;dur=<ms>;desc="<count>"". Names are [A-Za-z0-9_.-] only; anything else is not read"""
    timing = next((v for k, v in headers.items() if k.lower() == "server-timing"), "") or ""
    return [[n, int(c), float(d)] for n, d, c in re.findall(r'(?:^|,)\s*([A-Za-z0-9_.-]{1,64});dur=([0-9]{1,9}(?:\.[0-9]{1,3})?);desc="([0-9]{1,9})"(?=\s*(?:,|$))', timing)
            if n not in ("app", "sql")]
TIMING = ("Prefer", "timing=statements")   # asks the core to name its statements' times (RFC 7240; an older core ignores it)


def never_connected(e):
    """True only when the request cannot have reached the server: the connection was refused or the name did not resolve"""
    reason = getattr(e, "reason", e)
    return isinstance(reason, (ConnectionRefusedError, socket.gaierror))


class Deadline(Exception):
    """an answer that began and did not end by its deadline: http() sends it again only when it is safe to resend (the core may
    have done the work: its headers came)"""


UNZIPPED_MAX = 128 << 20  # an answer unzipped: 16 times MAX_BYTES, one answer's byte budget


def unzipped(headers, body):
    """the body as sent, gzip undone when the answer says it is gzipped (16 Dec: pkg asked for none, and a get_nodes of 50 records
    with their facts came uncompressed)"""
    if (headers.get("Content-Encoding") or "").strip().lower() == "gzip" and body:
        unzip = zlib.decompressobj(16 + zlib.MAX_WBITS)  # bounded: an oversized answer is refused, never held whole (rule 5's guards)
        out = unzip.decompress(body, UNZIPPED_MAX)
        if unzip.unconsumed_tail:
            raise Unparsed("the answer unzips past %d bytes" % UNZIPPED_MAX)
        return out
    return body


def read_by(response, end, url):
    """the whole body by the monotonic time `end` (give or take one read's socket timeout), or Deadline. read1 returns what one read brings,
    so a body that trickles in is seen trickling"""
    held = []
    while True:
        if time.monotonic() > end:
            raise Deadline("no whole answer from %s by its deadline" % urllib.parse.urlsplit(url).path)
        more = response.read1(1 << 16)
        if not more:
            return b"".join(held)
        held.append(more)


# ── Sign-in: the endpoint's own OAuth, as a native client (RFC 8252 loopback) ──────────────────────────────────────────────

def store_path(origin):
    return os.path.join(HOME, urllib.parse.urlsplit(origin).netloc.replace(":", "_") + ".json")


def load_store(origin):
    try:
        return json.load(open(store_path(origin)))
    except (OSError, ValueError):
        return None


def same_origin(url, origin):
    """True when url has the scheme, host and port of origin (a default port written out or not)"""
    try:
        a, b = urllib.parse.urlsplit(url), urllib.parse.urlsplit(origin)
        ports = {"https": 443, "http": 80}
        return (a.scheme, a.hostname, a.port or ports.get(a.scheme)) == (b.scheme, b.hostname, b.port or ports.get(b.scheme))
    except (ValueError, TypeError, AttributeError):
        return False


def posts_only_to(origin, url, what):
    """a credential goes only to the sign-in's own origin: else stop, naming both, before anything is sent"""
    if not isinstance(url, str) or not same_origin(url, origin):
        shown = url if isinstance(url, str) else repr(url)
        parts = urllib.parse.urlsplit(shown) if isinstance(url, str) else None
        there = "%s://%s" % (parts.scheme, parts.netloc) if parts and parts.scheme else shown
        raise SystemExit("the %s for the sign-in to %s is at another origin, %s: nothing was sent. Sign in again: "
                         "`python3 -m pkg signin --brain %s`" % (what, origin, there, origin))
    return url


def save_store(origin, store):
    """written whole or not at all: each writer its own tmp file (several threads renewing at once never share one), then one rename"""
    store = dict(store, origin=origin)                  # the origin kept with the sign-in: what brain_origin() reads back
    os.makedirs(HOME, mode=0o700, exist_ok=True)
    path = store_path(origin)
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(store, f)
    os.replace(tmp, path)


RENEWING = threading.Lock()


@contextlib.contextmanager
def renewing(origin):
    """one renewal at a time for a sign-in: across this process's threads and across processes (a lock file beside the store)"""
    os.makedirs(HOME, mode=0o700, exist_ok=True)
    with RENEWING, open(store_path(origin) + ".lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def signin(origin, open_browser=webbrowser.open, timeout=300):
    """Register a client, open the browser on the brain's sign-in, catch the code on a loopback port, trade it for tokens."""
    status, _, body = http("GET", origin + "/.well-known/oauth-authorization-server/api/oauth")
    if status != 200:
        raise SystemExit("this brain offers no MCP sign-in (%s on its authorization-server metadata)" % status)
    endpoints = json.loads(body)
    for name in ("token_endpoint", "registration_endpoint", "authorization_endpoint"):   # one rule: every endpoint is the brain's own
        posts_only_to(origin, endpoints.get(name), name.replace("_", " "))

    answer = {}
    catcher = HTTPServer(("127.0.0.1", 0), callback_handler(answer))
    redirect = "http://127.0.0.1:%d/callback" % catcher.server_port
    status, _, body = http("POST", endpoints["registration_endpoint"], {
        "redirect_uris": [redirect], "client_name": "pkg wire", "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"]})
    if status != 201:
        raise SystemExit("registration refused: %s %s" % (status, body[:200].decode(errors="replace")))
    client_id = json.loads(body)["client_id"]

    verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(24)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    url = endpoints["authorization_endpoint"] + "?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": redirect, "state": state, "resource": origin + "/mcp",
        "code_challenge": challenge, "code_challenge_method": "S256", "scope": "brain"})
    waiting = threading.Thread(target=lambda: [catcher.handle_request() for _ in range(5) if not answer], daemon=True)
    waiting.start()
    print("Sign in to %s in the browser." % origin, file=sys.stderr)
    open_browser(url)
    waiting.join(timeout)
    catcher.server_close()

    if not answer:
        raise SystemExit("no sign-in came back within %d s" % timeout)
    if answer.get("state") != state:
        raise SystemExit("the sign-in came back with another state: refused")
    if "code" not in answer:
        raise SystemExit("sign-in refused: %s" % (answer.get("error_description") or answer.get("error")))
    status, _, body = http("POST", endpoints["token_endpoint"], {
        "grant_type": "authorization_code", "code": answer["code"], "client_id": client_id, "redirect_uri": redirect,
        "code_verifier": verifier, "resource": origin + "/mcp"}, form=True)
    if status != 200:
        raise SystemExit("token exchange refused: %s" % json.loads(body or b"{}").get("error_description", status))
    tokens = json.loads(body)
    save_store(origin, {"client_id": client_id, "token_endpoint": endpoints["token_endpoint"],
                        "refresh_token": tokens["refresh_token"], "access_token": tokens["access_token"],
                        "expires": int(time.time()) + int(tokens.get("expires_in", 3600)) - 60})
    return True


def callback_handler(answer):
    """the loopback page the browser is sent back to: it keeps the code and says the person may close the tab"""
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


def access_token(origin, renew=False):
    """the stored access token while it lasts; else (or when the brain said 401 to it) a new one from the refresh token"""
    store = load_store(origin)
    if not store:
        raise SystemExit("not signed in to %s: run `python3 -m pkg signin --brain %s`" % (origin, origin))
    if not renew and store.get("access_token") and store.get("expires", 0) > time.time():
        return store["access_token"]
    stale = store.get("access_token")
    with renewing(origin):                              # the refresh token turns on each use: one renewal, the rest take its token
        store = load_store(origin) or store
        if store.get("access_token") and store.get("expires", 0) > time.time() and (not renew or store["access_token"] != stale):
            return store["access_token"]
        kept = store.get("origin")                      # older files keep none: the origin the file is named for is the sign-in's
        if kept and not same_origin(kept, origin):
            raise SystemExit("the sign-in kept for %s names another origin, %s: nothing was sent. Sign in again: "
                             "`python3 -m pkg signin --brain %s`" % (origin, kept, origin))
        status, _, body = http("POST", posts_only_to(origin, store.get("token_endpoint"), "token endpoint"), {
            "grant_type": "refresh_token", "refresh_token": store["refresh_token"], "client_id": store["client_id"],
            "resource": origin + "/mcp"}, form=True)
        if status != 200:
            raise SystemExit("the sign-in to %s has ended (%s): run signin again"
                             % (origin, json.loads(body or b"{}").get("error_description", status)))
        tokens = json.loads(body)
        store.update(access_token=tokens["access_token"], refresh_token=tokens.get("refresh_token", store["refresh_token"]),
                     expires=int(time.time()) + int(tokens.get("expires_in", 3600)) - 60)
        save_store(origin, store)
        return store["access_token"]


# ── The /mcp endpoint ──────────────────────────────────────────────────────────────────────────────────────────────────────

CALLS = {}           # tool -> [calls, seconds, the core's own seconds (Server-Timing app), bytes received] since the process
                     # began: read by pkg.hot to say where a plan's time goes, in the core or on the way
READ_TIMEOUTS = (12, 35, 35)   # a read tool's waits, per try (tuning): a lost read (no answer at all: 18 Dec,
# a find 41 s for 3.4 s of core time while a node was removed) is sent again after 12 s, not 35; a slow one still gets the full 35 s
# on its resend. Reads only (is_read): a resend of one changes nothing. A plan's reads answer in 0.1-2.6 s (17-18 Dec installs)
RPC_TIMEOUT = 35    # seconds for one /mcp answer: the core ends every transaction at 30 s, so a request with no answer by 35 s was lost
                    # between the edge and brain-api (1-3 in 40 under load, 16 Dec) and is sent again when repeatable(): reads, and
                    # writes that carry a request_id (the core answers a resend from its receipt). It was 120 s


class Mcp:
    """One MCP session: JSON-RPC over HTTP, as the signed-in person."""

    def __init__(self, origin, token=None):
        self.origin, self.url, self.fixed_token = origin, origin + "/mcp", token
        self.session_id, self.last_id = None, 0
        self.last_app, self.last_bytes = 0.0, 0         # the last answer's Server-Timing app seconds and its size (CALLS)
        self.caps = None                                 # (batch_takes, batch_ops): read once per core build, see capabilities()
        self.who = None                                  # the caller's id, read once per client (caller())
        self.broker_id = None                            # the broker's id, read once per client (broker())

    def token(self, renew=False):
        return self.fixed_token or access_token(self.origin, renew)

    def fork(self):
        """another client on the same session and token, for a worker thread"""
        other = Mcp(self.origin, self.token())
        other.session_id, other.caps, other.who, other.broker_id = self.session_id, self.caps, self.who, self.broker_id
        return other

    def caller(self):
        """the caller's id, read once per client (speed: the core's wait probe named whoami's own-space statement as most of an
        install's database time): GET /v1/whoami?space=0 skips that statement; any other answer falls back to the MCP whoami"""
        if self.who: return self.who
        try:
            status, _, body = http("GET", self.origin + "/v1/whoami?space=0",
                                   headers={"Authorization": "Bearer " + self.token(), "Accept": "application/json"}, timeout=30)
            who = json.loads(body).get("caller") if status == 200 else None
        except (OSError, ValueError, AttributeError, Deadline):
            who = None
        self.who = who if isinstance(who, str) and who else self.call("whoami", {})["caller"]
        return self.who

    def broker(self):
        """the id of the broker this brain runs with (GET /v1/setting: the core setting broker_identity, or the deploy's), or None when it names none"""
        if self.broker_id: return self.broker_id
        status, _, body = http("GET", self.origin + "/v1/setting?key=broker_identity",
                               headers={"Authorization": "Bearer " + self.token(), "Accept": "application/json"}, timeout=30)
        try: answer = json.loads(body)
        except ValueError: answer = None
        if status != 200 or not isinstance(answer, dict):
            raise Refused("the brain did not say which broker it runs with: %s %s" % (status, answer.get("error", "") if isinstance(answer, dict) else ""))
        value = answer.get("value")
        if value is not None and not (isinstance(value, str) and re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", value)):
            raise Refused("the brain names a broker that is not an id")
        self.broker_id = value
        return value

    def open(self):
        """initialize only. tools/list is not asked here: under load it took ~125 s for a 316 KB answer (16 Dec), past the 120 s
        HTTP timeout, and pkg needs only the batch tool's schema from it, which capabilities() keeps per core build"""
        self.rpc("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                "clientInfo": {"name": "pkg-wire", "version": "1"}})
        self.rpc("notifications/initialized", notification=True)
        return self

    @property
    def batch_takes(self):
        return self.capabilities()[0]

    @batch_takes.setter
    def batch_takes(self, takes):
        self.caps = (set(takes), self.caps[1] if self.caps else None)

    @property
    def batch_ops(self):
        return self.capabilities()[1]

    @batch_ops.setter
    def batch_ops(self, ops):
        self.caps = (self.caps[0] if self.caps else set(), ops)

    def capabilities(self, fresh=False):
        """(the batch tool's argument names, its ops or None): from ~/.cache/vexa-pkg/tools-<host>.json while the core's build
        (/readyz code_step and schema) is the one it was read from; else, or when fresh, from tools/list once, and kept"""
        if self.caps is not None and not fresh:
            return self.caps
        path, build = tools_cache(self.origin), core_build(self.origin)
        if not fresh and build is not None:
            try:
                kept = json.load(open(path))
                if kept.get("build") == build:
                    self.caps = (set(kept["takes"]), None if kept["ops"] is None else set(kept["ops"]))
                    return self.caps
            except (OSError, ValueError, KeyError, TypeError):
                pass
        tools = {tool["name"]: tool for tool in self.rpc("tools/list", {}).get("tools", [])}
        takes = set(((tools.get("batch") or {}).get("inputSchema") or {}).get("properties", {}))
        self.caps = (takes, batch_ops(tools.get("batch")))
        if build is not None:
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                tmp = "%s.%d.%s" % (path, os.getpid(), secrets.token_hex(4))
                with open(tmp, "w") as f:
                    json.dump({"build": build, "takes": sorted(takes), "ops": None if self.caps[1] is None else sorted(self.caps[1])}, f)
                os.replace(tmp, path)
            except OSError:
                pass
        return self.caps

    def call(self, tool, arguments):
        at = time.time()
        try:
            result = self.rpc("tools/call", {"name": tool, "arguments": arguments})
        finally:                                        # where a plan's seconds go: tool calls by name (pkg.hot's phases)
            took = CALLS.setdefault(tool, [0, 0.0, 0.0, 0])
            took[0] += 1
            took[1] += time.time() - at
            took[2] += self.last_app
            took[3] += self.last_bytes
            slowest(tool, arguments, time.time() - at, self.last_app, getattr(self, "last_sql", None))
        answer = result.get("structuredContent")
        if answer is None:
            answer = json.loads(result["content"][0]["text"])
        if result.get("isError"):
            raise Refused(json.dumps(answer))
        return answer

    def rpc(self, method, params=None, notification=False, renewed=False):
        self.last_id += 1
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if not notification:
            message["id"] = self.last_id
        headers = {"Authorization": "Bearer " + self.token(renewed), "Accept": "application/json, text/event-stream",
                   "MCP-Protocol-Version": PROTOCOL, TIMING[0]: TIMING[1]}
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        # Account for the entire envelope, including the request id. Send those same
        # bytes on every transport attempt. No escaping expansion for non-ASCII text.
        if method == "tools/call" and params.get("name") == "batch":
            raw = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode()
            if len(raw) >= 1 << 20 and params["arguments"].get("dry_run"):
                print("pkg batch dry-run bytes: compact=%d previous=%d" %
                      (len(raw), len(json.dumps(message).encode())), file=sys.stderr, flush=True)
            message = raw
            self.batch_size = len(raw)
            if len(message) > 8 << 20:
                raise Refused("batch request is %d bytes including JSON-RPC, limit %d" % (len(message), 8 << 20))
        status, response_headers, body = http("POST", self.url, message, headers, timeout=NOTIFY_TIMEOUT if notification else
                                              READ_TIMEOUTS if is_read(method, params) and method != "tools/list" else RPC_TIMEOUT,
                                              resend=repeatable(method, params))
        self.session_id = next((v for k, v in response_headers.items() if k.lower() == "mcp-session-id"), None) or self.session_id   # a proxy may lower-case it
        self.last_app, self.last_bytes = app_seconds(response_headers), len(body or b"")
        self.last_sql = statements(response_headers)
        timed = timings(response_headers)
        with SLOW_LOCK:
            for n, c, ms in self.last_sql:
                e = STMTS.setdefault(n, [0, 0.0]); e[0] += c; e[1] += ms
            for n, c, ms in timed:
                e = TIMED.setdefault(n, [0, 0.0]); e[0] += c; e[1] += ms
        if notification:
            return None
        if status == 401 and not renewed and not self.fixed_token:     # the access token ended before its stored expiry
            self.last_id -= 1
            return self.rpc(method, params, notification, renewed=True)
        if status == 401:
            raise SystemExit("the brain refused the sign-in (401): run signin again")
        for wait in RETRY_WAITS + (None,):              # a stalled brain behind the edge: once more, only what is safe to repeat
            if status == 200:
                try:
                    return self.answer_to(self.last_id, body)
                except Unparsed as e:
                    why = str(e)
            elif status in STALLED or status in AWAY and is_read(method, params):
                why = "HTTP %s from the edge" % status
            else:
                break
            if wait is None or not repeatable(method, params):
                if status == 200:
                    raise Refused("the brain's answer did not parse (%s)%s" % (why, "" if repeatable(method, params) else
                                  ": not repeated, a write that is neither a dry run nor carries a request_id"))
                break
            print("pkg wire: %s on %s; again in %ss" % (why, what_call(method, params), wait), file=sys.stderr, flush=True)
            label = "unparsed" if status == 200 else "http_%d" % status
            transport_count(what_call(method, params), rpc_pause_s=wait, **{label: 1})
            sleep(wait)
            status, response_headers, body = http("POST", self.url, message, headers, resend=repeatable(method, params),
                                                  timeout=READ_TIMEOUTS if is_read(method, params) and method != "tools/list" else RPC_TIMEOUT)
            self.session_id = next((v for k, v in response_headers.items() if k.lower() == "mcp-session-id"), None) or self.session_id
        if status == 413:
            size = len(message if isinstance(message, bytes) else json.dumps(message).encode())
            raise Refused("HTTP 413: %s request rejected (%d bytes)" % (what_call(method, params), size))
        raise Refused("HTTP %s: %s" % (status, body[:300].decode(errors="replace")))

    @staticmethod
    def answer_to(request_id, body):
        """the result for this request, from a JSON answer or an SSE stream. A body cut short (a 200 the edge truncated) or
        holding no answer is Unparsed: the caller may ask again when that is safe (repeatable)"""
        try:
            lines = [body.decode()] if body[:1] == b"{" else body.decode().splitlines()
        except UnicodeDecodeError as e:
            raise Unparsed("not utf-8: %s" % e) from e
        for line in lines:
            line = line[len("data:"):].strip() if line.startswith("data:") else line.strip()
            if not line.startswith("{"):
                continue
            try:
                response = json.loads(line)
            except ValueError as e:
                raise Unparsed("%s: %s after %d bytes" % (type(e).__name__, e, len(body))) from e
            if response.get("id") == request_id:
                if "error" in response:
                    raise Refused(json.dumps(response["error"]))
                return response["result"]
        raise Unparsed("no answer to request %s in %d bytes" % (request_id, len(body)))


# ── A stalled brain: what is asked again, and when ─────────────────────────────────────────────────────────────────────────

STALLED = {520, 522, 524, 525}      # the edge (Cloudflare) gave up on the brain: no answer of the brain's own
AWAY = {502, 503}                   # no pod took the request, or one is being replaced: asked again for reads only
RETRY_WAITS = (5, 15, 30)           # seconds before each new try
sleep = time.sleep                  # tests set it
# TODO: read this from tools/list (a read tool is listed without request_id: core/api/mcp.py) instead of a copy of the core's list
READS = {"whoami", "find", "get_node", "get_nodes", "walk"}   # the core's read tools on /mcp (core/api/mcp.py MCP_OFFER less
# batch): asked again freely. A package's declared tool (open_by_key, ...) is listed by the core as a writer (mcp.py: "every
# declared tool writes"), so it is asked again only with a request_id or as a dry run, as any write is
SAFE_METHODS = {"initialize", "tools/list", "ping", "resources/list", "prompts/list",
                "notifications/initialized"}     # the core answers every notification with nothing and keeps nothing of it
# (core/api/mcp.py: "notifications/initialized and any other notification"), so it is sent again when lost: 18 Dec 2026, two
# installs of a new package failed on this one message lost in the network (TimeoutError, wire.py open), as did a recheck on 17 Dec
NOTIFY_TIMEOUT = 10                  # seconds for a notification's answer: the core answers it at once, with nothing (tuning)


class Unparsed(Refused):
    """an answer that did not parse: cut short, or none for this request"""


def repeatable(method, params):
    """True when asking again cannot apply a write twice: the protocol's reads, a read tool, a dry run (it keeps nothing), or
    a write carrying a request_id (the core answers a repeated one from its receipt and applies it once: core/api/server.py
    write() and replayed(), core/sql/49-request.sql core_receipt, a twin in flight caught by fact_once). A write without one
    is never asked again: it may have landed."""
    if method in SAFE_METHODS:
        return True
    if method != "tools/call":
        return False
    params = params or {}
    arguments = params.get("arguments") or {}
    return params.get("name") in READS or arguments.get("dry_run") is True or bool(arguments.get("request_id"))


def is_read(method, params):
    return method in SAFE_METHODS or method == "tools/call" and (params or {}).get("name") in READS


def what_call(method, params):
    return (params or {}).get("name") or method if method == "tools/call" else method


# ── Reading: what install.py's plan reads (its B) ──────────────────────────────────────────────────────────────────────────

MAX_BYTES = 8 << 20     # one answer's byte budget (get_node cuts a record to its default otherwise)
def workers_from_env(env=None):
    """VEXA_PKG_WORKERS: how many records are read at once (1..16); anything else is the default, 8. An install while people use the
    brain runs at 2: planning is slower, their pages are not (12 Dec: a company page 6.8 s during an 8-worker install, 1.3 s after)"""
    raw = (os.environ if env is None else env).get("VEXA_PKG_WORKERS", "")
    return int(raw) if raw.isdigit() and 1 <= int(raw) <= 16 else 8


WORKERS = workers_from_env()   # records read at once, each worker on its own MCP session with the same token
KEY_NAMESPACE = "4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12"


def key_id(caller, key):
    """the id of the caller's record at a key, as the core computes it (core_key_id, core/sql/23-own-ids.sql)"""
    digest = bytearray(hashlib.sha256(("%s:%s:%s" % (KEY_NAMESPACE, str(uuid.UUID(caller)), key)).encode()).digest()[:16])
    digest[6] = (digest[6] & 15) | 128
    digest[8] = (digest[8] & 63) | 128
    return str(uuid.UUID(bytes=bytes(digest)))


def space_key_id(space, key):
    """the id of the record at a key in a Group's key space, as the core computes it (core_space_key_id, core/sql/37-space-keys.sql)"""
    digest = bytearray(hashlib.sha256(("%s:space:%s:%s" % (KEY_NAMESPACE, str(uuid.UUID(space)), key)).encode()).digest()[:16])
    digest[6] = (digest[6] & 15) | 128
    digest[8] = (digest[8] & 63) | 128
    return str(uuid.UUID(bytes=bytes(digest)))


# kind_counts() pages every record the caller can see (130k+ on a live brain): minutes. Within one run (plan, write, plan
# again) the counts are read once and kept; they decide nothing an install writes, only what its report shows as unowned.
COUNTS, COUNTS_FOR_S = {}, 3600


def counts_file(origin, caller):
    name = hashlib.sha256(json.dumps([origin, caller]).encode()).hexdigest()[:16]
    return os.path.join(os.path.expanduser("~/.cache/vexa-pkg"), "counts-%s.json" % name)


def counts_on_disk(origin, caller):
    """the last run's counts for this brain and caller, if under COUNTS_FOR_S old: a dry run and the install after it count once"""
    if origin is None:
        return None
    try:
        with open(counts_file(origin, caller)) as f:
            at, counts = json.load(f)
        return (at, {None if k == "" else k: v for k, v in counts.items()})
    except (OSError, ValueError):
        return None


def keep_counts(origin, caller, counts):
    if origin is None:
        return
    path = counts_file(origin, caller)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump([time.time(), {"" if k is None else k: v for k, v in counts.items()}], f)


META_FIELDS = {"package", "version", "names", "uses", "types", "links"}   # a kept release meta has exactly these
RELEASES = os.path.join(os.path.expanduser("~/.cache/vexa-pkg"), "releases")   # release_meta, by release id: releases never change


def release_path(origin, record_id):
    return os.path.join(RELEASES, "whole-" + hashlib.sha256(("%s|%s" % (origin, record_id)).encode()).hexdigest()[:32] + ".json")


def is_release(key, record_id, record):
    """the kept record is the release at the key: its id, and a PackageRelease body whose package@version is the key's"""
    if not (isinstance(record, dict) and set(record) == {"id", "rev", "body"} and record["id"] == record_id and isinstance(record["body"], str)):
        return False
    try:
        body = json.loads(record["body"])
    except ValueError:
        return False
    return isinstance(body, dict) and body.get("kind") == "PackageRelease" and key == "release:%s@%s" % (body.get("package"), body.get("version"))


def kept_release(origin, key, record_id):
    """a release record kept on disk (keep_release), or None: releases are written once and never rewritten (install.release_body),
    so the one kept is the one the brain holds. One not of its shape, or not this release, is not trusted: read live"""
    try:
        with open(release_path(origin, record_id)) as f:
            record = json.load(f)
    except (OSError, ValueError):
        return None
    return record if is_release(key, record_id, record) else None


def keep_release(origin, key, record):
    if not is_release(key, record["id"], record):
        return
    try:
        os.makedirs(RELEASES, mode=0o700, exist_ok=True)
        path = release_path(origin, record["id"])
        tmp = "%s.%d.tmp" % (path, os.getpid())
        with open(tmp, "w") as f:
            json.dump(record, f)
        os.replace(tmp, path)
    except OSError:
        pass                                            # a cache it cannot write: read live next time, as before


class LiveBrain:
    """install.py's B, read live over MCP as the caller. Each key and each kind is read once, when the plan first needs it."""

    def __init__(self, client, caller=None):
        self.client = client
        self.caller = caller or (client.caller() if hasattr(client, "caller") else client.call("whoami", {})["caller"])
        self.keys, self.kinds, self.records, self.counts, self.filed, self.groups = {}, {}, {}, None, {}, {}
        self.thin = set()           # records read with their substrate facts only (thin_read): all a plan reads of them
        self.log = new_log()        # every read this brain answered, as the brain answered it: what a plan made of it depends on
                                    # nothing else, so the same reads answered the same way make the same plan (replay)

    def keep(self, record_id, record, full=False):
        """a record as the brain answered it: held, and logged (its fingerprint) for replay"""
        self.records[record_id] = record
        self.log["full" if full else "ids"][record_id] = fingerprint(record, full)
        if full:
            self.thin.discard(record_id)
        return record

    def thin_many(self, ids):
        """the records at these ids not held yet, read at once (get_nodes, 50 to a call, WORKERS calls at once), each as
        thin_read reads one; a missing one is None. Returns every id's record, held ones included, in order"""
        todo = [i for i in dict.fromkeys(ids) if i and i not in self.records]
        for record_id, record in zip(todo, thin_records(self.client, todo)):
            self.thin.add(record_id)
            self.keep(record_id, record)
        return [self.records.get(i) for i in ids]

    def thin_read(self, client, record_id):
        """a record for the plan: body, links, grants and its substrate facts only. Its other facts are history (a shell:file:
        record keeps one core fact per revision holding the whole file, hundreds of KB each), which no plan reads; one that
        needs them asks full()"""
        self.thin.add(record_id)
        return full_record(client, record_id, missing_ok=True, fact_kinds="substrate")

    def full(self, record_id):
        """a record with every fact: read again whole, once, when it was read thin (the closed-group check counts its member facts)"""
        if record_id in self.thin or record_id not in self.records:
            self.keep(record_id, full_record(self.client, record_id, missing_ok=True), full=True)
        return self.records[record_id]

    def sid(self, key):
        return key_id(self.caller, key)

    def broker(self):
        """the id of this brain's broker, or None: read once, and logged as a query, so a replay asks it again"""
        key = json.dumps(["broker"])
        if key not in self.log["queries"]:
            self.log["queries"][key] = self.client.broker()
        return self.log["queries"][key]

    def read(self, key):
        if key not in self.keys:
            kept = kept_release(getattr(self.client, "origin", ""), key, self.sid(key)) if key.startswith("release:") else None
            if kept:                                                # a release never changes: read once, kept on disk
                self.keys[key] = kept
                return kept
            record = self.get(self.sid(key))                       # one read a record, whether asked by key or by id
            self.keys[key] = None if record is None else {"id": record["id"], "rev": record["rev"], "body": record["body"]}
            if record is not None and key.startswith("release:"):
                keep_release(getattr(self.client, "origin", ""), key, self.keys[key])
        return self.keys[key]

    def kinds_of(self, ids):
        """{id: its body's kind, or None when hidden, absent or with no kind}: a record held already answers from what is held;
        the rest are read for that one field only (read_kinds), once, logged as a query so a replay asks the same again"""
        ids = list(dict.fromkeys(i for i in ids if i))
        out = {i: body_kind(self.records[i]) for i in ids if i in self.records}
        todo = [i for i in ids if i not in out]
        if todo:
            key = json.dumps(["kinds_of", todo])
            if key not in self.log["queries"]:
                self.log["queries"][key] = read_kinds(self.client, todo)
            out.update(self.log["queries"][key])
        return out

    def get(self, record_id):
        if record_id not in self.records:
            self.keep(record_id, self.thin_read(self.client, record_id))
        return self.records[record_id]

    def of_kind(self, kind):
        if kind not in self.kinds:
            self.held_kind(kind, kind_ids(self.client, kind))
        return self.kinds[kind]

    def held_kind(self, kind, ids):
        """the records of a kind, by the ids find answered: the ones held kept, the rest read in bulk (thin)"""
        self.log["kinds"][kind] = list(ids)
        self.kinds[kind] = [r for r in self.thin_many(ids) if r is not None]
        return self.kinds[kind]

    def warm(self, keys=()):
        """read at once what every plan starts with: the Installed records, each one's current Setup, and keys
        the caller knows it will ask for. A plan then reads only what is new to it. Every record in bulk (get_nodes), thin:
        a plan reads their bodies, links and grants (a Setup's history of facts it never reads; full() reads one whole)."""
        if isinstance(self.client, Mcp) and getattr(self.client, "_has_get_nodes", None) is None:
            # The capability probe has no record ids and does not depend on the Installed search.
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                probe = pool.submit(has_get_nodes, self.client.fork())
                installed = kind_ids(self.client, "Installed")
                self.client._has_get_nodes = probe.result()
        else:
            installed = kind_ids(self.client, "Installed")
        self.thin_many([self.sid(key) for key in keys] + installed)
        self.held_kind("Installed", installed)
        current = self.current_setups()
        if current is None:                             # one it cannot name for sure: every Setup ever written, as before
            self.held_kind("Setup", kind_ids(self.client, "Setup"))
        else:
            self.kinds["Setup"] = current
            self.setups_narrow = True
        return self                                     # the releases: read when a plan needs one whole, else release_meta

    def release_meta(self, key):
        """what a plan reads of another package's release: {package, version, names, uses, types, links}, not its files. A release is
        written once and never rewritten (install.release_body), so this is kept on disk by the release's id (RELEASES) and read from
        there on later runs: reading every installed release whole each install was 8 MB on a live deployment (the Shell's alone 3.4 MB). None when
        the brain holds no release at the key"""
        if not hasattr(self, "metas"):
            self.metas = {}
        record_id = self.sid(key)
        if record_id in self.metas:
            return self.metas[record_id]
        path = os.path.join(RELEASES, hashlib.sha256(("%s|%s" % (getattr(self.client, "origin", ""), record_id)).encode()).hexdigest()[:32] + ".json")
        meta = None
        if key not in self.keys and record_id not in self.records:
            try:
                with open(path) as f:
                    meta = json.load(f)
            except (OSError, ValueError):
                meta = None
            if not (isinstance(meta, dict) and set(meta) == META_FIELDS and isinstance(meta.get("package"), str)
                    and isinstance(meta.get("links"), list) and all(isinstance(meta.get(k), (dict, type(None))) for k in ("names", "uses"))
                    and isinstance(meta.get("types"), (list, type(None)))):
                meta = None                             # a kept file not of this shape is not trusted: read the release live
        if meta is None:
            record = self.read(key)
            if record is None:
                self.metas[record_id] = None
                return None
            body = json.loads(record["body"]) if isinstance(record["body"], str) else record["body"]
            from .refs import link_codes
            meta = {k: body.get(k) for k in ("package", "version", "names", "uses", "types")}
            meta["links"] = sorted(link_codes((body.get("files") or {}).get("package.py") or ""))
            try:
                os.makedirs(RELEASES, mode=0o700, exist_ok=True)
                tmp = "%s.%d.tmp" % (path, os.getpid())
                with open(tmp, "w") as f:
                    json.dump(meta, f)
                os.replace(tmp, path)
            except OSError:
                pass                                    # a cache it cannot write: read whole next time, as before
        self.metas[record_id] = meta
        return meta

    def ever_of_kind(self, kind):
        """every record of a kind the installer can read, ended ones included (find's ended=1), read in bulk (thin): what
        install.check_group_members reads Setups by, so an uninstalled package's still counts"""
        ids = list(dict.fromkeys(r["id"] for r in pages(self.client, {"kind": kind, "lim": 200, "body_bytes": IDS_ONLY, "ended": True})))
        return [r for r in self.thin_many(ids) if r is not None]

    def members_of_group(self, group_id):
        """the ids of a Group's members: its incoming `member` links, one hop (walk)"""
        out = self.client.call("walk", {"node": group_id, "kind": "member", "dir": "in", "depth": 1, "lim": 200})
        return [r["id"] for r in out.get("results", [])]

    def every_setup(self):
        """every Setup ever written (a name new to a package is checked against all of them, a dropped Kind's frozen one included):
        read now when warm() held only the current ones"""
        if getattr(self, "setups_narrow", False):
            self.held_kind("Setup", kind_ids(self.client, "Setup"))
            self.setups_narrow = False
        return self.of_kind("Setup")

    def current_setups(self):
        """each installed package's own Setup, setup:<package>/<installed version>, landed on "all": what a plan reads Setups for
        (whose names a release may not take, the landed version, who still holds a declaration). Not every Setup ever written: one
        per install, so reading them all grew with every install. None when one cannot be named or is not landed (an install
        that stopped before its landing): then the caller reads every Setup, as before"""
        keys = []
        for record in self.kinds["Installed"]:
            body = record.get("body")
            body = json.loads(body) if isinstance(body, str) else body
            name, version = str((body or {}).get("package") or "").lower(), (body or {}).get("version")
            if not name or not version or self.sid("installed:" + name) != record["id"]:
                self.setups_why = "an Installed record not at installed:<its package>: %s" % (name or "no package")[:64]
                return None
            keys.append((body["package"], "setup:%s/%s" % (name, version)))
        records = self.thin_many([self.sid(key) for _, key in keys])
        landed = lambda r: r is not None and any(l.get("kind") == 110 and l.get("dir") == "in" and l.get("id") == "00000000-0000-0000-0000-000000000001"
                                                 for l in r.get("links", []))
        # a package whose installed version's Setup is not landed (an install that stopped before its landing): that Setup and the
        # package's newest landed one (found by its name, newest written first), not every Setup of every package (People 1.46.27:
        # 863 Setups, 2.15 MB, read on each install; the newest landed Setup is what owns). None, and so every
        # Setup as before, when a package cannot be named or has no landed Setup
        out, whole = [r for r in records if landed(r)], sorted({p for (p, _), r in zip(keys, records) if not landed(r)})
        for package in whole:                           # its installed Setup (not landed) and its newest landed one, newest written first
            mine = [r for (p, _), r in zip(keys, records) if p == package and r is not None]
            query = {"kind": "Setup", "where": {"all": [{"path": "record.name", "op": "eq", "value": package}]},
                     "body_bytes": IDS_ONLY}
            if not mine and isinstance(self.client, Mcp):
                # A missing key need not mean an empty history. Only a complete empty
                # search under this caller can avoid sorting the history by time.
                probe = self.client.call("find", dict(query, order="seq", lim=1))
                if probe.get("results") == [] and not any(probe.get(k) for k in ("cursor", "left_out", "partial")):
                    continue
            ids = [x["id"] for x in pages(self.client, dict(query, order="at", lim=200))]
            if not ids and not mine:                    # no Setup at its key and none by its name: a package that ships none
                continue                                # (Audiences: package.py only); reading every Setup would add none of it
            found = None
            for i in range(0, len(ids), 5):             # a few at a time: the newest landed one is near the front
                part = [r for r in self.thin_many(ids[i:i + 5]) if r]
                found = next((r for r in part if landed(r)), None)
                if found:
                    break
            if found is None:
                self.setups_why = "no landed Setup of %s among %d" % (package[:64], len(ids))
                return None
            version = lambda r: (json.loads(r["body"]) if isinstance(r.get("body"), str) else r.get("body") or {}).get("version")
            if not isinstance(version(found), int):
                self.setups_why = "the landed Setup of %s has no whole-number version" % package[:64]
                return None
            # newest written is not newest version (an older landed Setup edited later): any landed one of a higher version wins
            higher = [x["id"] for x in pages(self.client, {"kind": "Setup", "where": {"all": [
                {"path": "record.name", "op": "eq", "value": package}, {"path": "record.version", "op": "gt", "value": version(found)}]},
                "lim": 200, "body_bytes": IDS_ONLY})]
            above = [r for r in self.thin_many(higher) if r and landed(r) and isinstance(version(r), int)]
            found = max(above, key=version) if above else found
            out += mine + [found]
        self.setups_whole_of = whole
        return out

    def of_kind_all(self, kinds):
        """every record of these kinds, the kinds read at once: their ids (find, the kinds in parallel), then every record in bulk"""
        return self.prefetch_whole((), kinds)

    def prefetch_whole(self, keys, kinds):
        """Only find on isolated clients runs in parallel. Keep every mutation of the plan and replay log on this thread."""
        todo = [k for k in dict.fromkeys(kinds) if k not in self.kinds]
        if not todo:
            return self.prefetch(keys) if keys else self
        with concurrent.futures.ThreadPoolExecutor(len(todo)) as pool:
            jobs = [pool.submit(kind_ids, self.client.fork(), k) for k in todo]
            if keys:
                self.prefetch(keys)
            found = [task.result() for task in jobs]
        self.thin_many([i for ids in found for i in ids])
        for kind, ids in zip(todo, found):
            self.held_kind(kind, ids)
        return self

    def prefetch(self, keys):
        """read at once, in bulk, the records at these keys that are not held yet: a plan then reads nothing one by one"""
        self.thin_many([self.sid(k) for k in dict.fromkeys(keys) if k not in self.keys])
        return self

    def get_many(self, ids):
        """the records at these ids, read at once, in bulk, the ones not held yet (as prefetch does keys)"""
        return self.thin_many(ids)

    # ── the narrow reads: what a plan from what changed reads of a kind instead of every record (install.data_scope) ──────

    def of_kind_since(self, kind, since):
        """the records of a kind written at or after `since` (an ISO time, the core's own clock: node.at, set on every write):
        find newest-written first (order at), page by page, until a page reaches past `since`; a page that is not in that
        order (a core that does not sort by at) is read to the end, so this never answers fewer than the records written since"""
        query = ("since", kind, since)
        if json.dumps(query) in self.log["queries"]:     # read already (narrow_many): the same ids, the records held
            return self.narrow(query, self.log["queries"][json.dumps(query)])
        return self.narrow(query, since_ids(self.client, kind, since))

    def release_sees(self, package):
        """[{id, version, grants}] of every PackageRelease of a package, without their bodies (a release holds its package's files,
        ~90 KB each; Shell's 391 read whole took 13 min, 17 Dec 2026): find names the ids and versions, then each release's grants
        alone, WORKERS at once. Only the release sweep reads this"""
        found = [(r["id"], as_obj(r.get("body")).get("version")) for r in pages(self.client, {
            "kind": "PackageRelease", "where": {"all": [{"path": "record.package", "op": "eq", "value": package}]},
            "lim": 200, "fields": ["package", "version"], "body_bytes": 400})
            if as_obj(r.get("body")).get("package") == package]

        def grants_of(client, record_id):
            first = {"id": record_id, "include": "grants", "grants_limit": LINKS_PAGE}
            try:
                node = client.call("get_node", first)
            except Refused as e:
                if '"status": 404' in str(e):
                    return None
                raise
            grants = list(node.get("grants") or [])
            while node.get("grants_next") is not None:
                node = client.call("get_node", dict(first, grants_after=node["grants_next"]))
                grants += node.get("grants") or []
            return grants
        sees = in_parallel(self.client, grants_of, [i for i, _ in found])
        return [{"id": i, "version": v, "grants": g} for (i, v), g in zip(found, sees) if g is not None]

    def of_kind_where(self, kind, where):
        """the records of a kind the core's find answers for a condition (where: predicate.v1). The caller filters what it reads
        again in Python: the core's condition only narrows the read, it never decides"""
        query = ("where", kind, json.dumps(where, sort_keys=True))
        if json.dumps(query) in self.log["queries"]:
            return self.narrow(query, self.log["queries"][json.dumps(query)])
        return self.narrow(query, [r["id"] for r in pages(self.client, {"kind": kind, "where": where, "lim": 200, "body_bytes": IDS_ONLY})])

    def narrow_many(self, since, where):
        """every kind's narrow reads at once, before a plan asks for them one kind after another: since {kind: time} and
        where {kind: condition}, each find on its own client, in parallel; then every record they name in one bulk read.
        of_kind_since and of_kind_where then answer from what this read (16 Dec: People's plan spent 85 of 100 s on them, in turn)"""
        todo = [("since", k, t) for k, t in since.items()] + [("where", k, json.dumps(w, sort_keys=True)) for k, w in where.items()]
        todo = [q for q in todo if json.dumps(q) not in self.log["queries"]]
        if not todo:
            return self

        def one(query):
            sort, kind, arg = query
            client = self.client.fork()
            if sort == "since":
                return since_ids(client, kind, arg)
            return [r["id"] for r in pages(client, {"kind": kind, "where": json.loads(arg), "lim": 200, "body_bytes": IDS_ONLY})]
        with concurrent.futures.ThreadPoolExecutor(min(len(todo), WORKERS)) as pool:
            found = list(pool.map(one, todo))
        for query, ids in zip(todo, found):
            self.log["queries"][json.dumps(query)] = list(dict.fromkeys(ids))
        self.thin_many([i for ids in found for i in ids])
        return self

    def narrow(self, query, ids):
        ids = list(dict.fromkeys(ids))
        self.log["queries"][json.dumps(query)] = ids
        return [r for r in self.thin_many(ids) if r is not None]

    def installed_facts(self, name, limit=20):
        """the newest package_installed facts on installed:<name> (logged: a plan narrowed by them is replayed by them too)"""
        return self.installed_facts_at(self.sid("installed:" + name), limit)

    def installed_facts_at(self, record_id, limit):
        key = json.dumps(("facts", record_id, limit))
        if key not in self.log["queries"]:
            try:
                node = self.client.call("get_node", {"id": record_id, "include": "facts", "fact_kinds": "package_installed",
                                                     "facts_limit": limit, "max_bytes": MAX_BYTES})
                # max_bytes: the tool door's default (tool_get_bytes, 40,000 seeded) held two install facts of People, each with its
                # shapes, so the last whole read fell out of sight and every kind was read whole again (People 1.46.25, 17 Dec)
                facts = node.get("facts") or []
            except Refused:
                facts = []
            self.log["queries"][key] = facts
        return self.log["queries"][key]

    def apply(self, ops, results):
        """after a write the core took whole: what it wrote, from the ops and the core's answer to each (id, rev), kept here so
        the next plan reads nothing again. A result with no rev for an edit or node is read again from the brain."""
        if len(results) != len(ops):                     # an answer that does not say what each op did: read it all again
            return self.refresh([v for op in ops for k, v in op.items() if k in ("id", "src", "dst", "node") and v]
                                + [self.sid(op["key"]) for op in ops if op.get("op") == "node"])
        again = []
        for op, result in zip(ops, results):
            result = result if isinstance(result, dict) else {}
            kind = op.get("op")
            if kind == "node":
                record_id = result.get("id") or self.sid(op["key"])
                body = op["body"]
                record = {"id": record_id, "rev": result.get("rev"), "body": body, "grants": [], "links": [], "facts": []}
                if record["rev"] is None:
                    again.append(record_id)
                self.records[record_id] = record
                self.keys.pop(op["key"], None)
                parsed = json.loads(body) if isinstance(body, str) else body
                if parsed.get("kind") in self.kinds:
                    self.kinds[parsed["kind"]].append(record)
            elif kind == "edit":
                record = self.records.get(op["id"])
                if record is None or result.get("rev") is None:
                    again.append(op["id"])
                    continue
                body = record["body"]
                parsed = json.loads(body) if isinstance(body, str) else dict(body)
                if "body" in op:
                    parsed = json.loads(op["body"]) if isinstance(op["body"], str) else op["body"]
                parsed.update(op.get("set", {}))
                for field in op.get("unset", []):
                    parsed.pop(field, None)
                record["body"] = json.dumps(parsed, ensure_ascii=False) if isinstance(body, str) else parsed
                record["rev"] = result["rev"]
                for key, held in list(self.keys.items()):
                    if held is not None and held["id"] == op["id"]:
                        del self.keys[key]
            elif kind in ("link", "unlink"):
                if op["kind"] == "member" and op["src"] in self.groups:    # an identity in its own Group (install.grant_ops)
                    held = [g for g in self.groups[op["src"]] if g != op["dst"]]
                    self.groups[op["src"]] = held + [op["dst"]] if kind == "link" else held
                if op["kind"] == "in" and op["dst"] in self.filed:
                    held = self.filed[op["dst"]]
                    self.filed[op["dst"]] = held + [op["src"]] if kind == "link" else [i for i in held if i != op["src"]]
                record = self.records.get(op["dst"])
                if record is not None and op["kind"] in ("see", "change"):
                    grant = {"holder": op["src"], "kind": op["kind"]}
                    grants = [g for g in record.get("grants", []) if not (g.get("holder") == op["src"] and g.get("kind") == op["kind"])]
                    record["grants"] = grants + [grant] if kind == "link" else grants
                elif op["kind"] == "in" and op["dst"] in self.filed:
                    again.append(op["src"])                  # the filing: the collection's members are held (above), its
                                                             # source's own links are read again
                elif record is not None or op["src"] in self.records:
                    again += [op["src"], op["dst"]]          # a link the plan may read off a record: read both again
            elif kind == "fact":
                record = self.records.get(op["node"])
                if record is None:
                    again.append(op["node"])
                else:
                    record["facts"] = [{"body": op["body"], "by": self.caller, "source": op.get("source")}] + record.get("facts", [])
            else:
                again += [v for k, v in op.items() if k in ("id", "src", "dst", "node")]
        if again:
            self.refresh([i for i in again if i])
        return self

    def members(self, collection_id):
        """the records filed in a collection, as walk answers it (get_node does not list `in` links on the collection)"""
        if collection_id not in self.filed:
            self.filed[collection_id] = members_of(self.client, collection_id)
            self.log["members"][collection_id] = list(self.filed[collection_id])
        return self.filed[collection_id]

    def groups_of(self, record_id):
        """the Groups a record is a member of (its own `member` links, one hop)"""
        if record_id not in self.groups:
            self.groups[record_id] = groups_of(self.client, record_id)
            self.log["groups"][record_id] = list(self.groups[record_id])
        return self.groups[record_id]

    def refresh(self, record_ids):
        """after a write: read again only the records it touched, where the plan's reads keep them (the hot loop)"""
        ids = list(dict.fromkeys(record_ids))
        fresh = dict(zip(ids, thin_records(self.client, ids)))
        self.thin.update(ids)
        for record_id, record in fresh.items():
            self.keep(record_id, record)
        for kind, records in self.kinds.items():
            self.kinds[kind] = [fresh.get(r["id"], r) for r in records if fresh.get(r["id"], r) is not None]
            held = {r["id"] for r in self.kinds[kind]}
            for record in fresh.values():
                body = record and record.get("body")
                if isinstance(body, str):
                    try:
                        body = json.loads(body)
                    except ValueError:              # a body that is no JSON ("all" is the word all): no kind
                        body = None
                if isinstance(body, dict) and body.get("kind") == kind and record["id"] not in held:
                    self.kinds[kind].append(record)
        for key in list(self.keys):
            if self.sid(key) in fresh:                                # a key read as missing before the write is read again too
                del self.keys[key]
        for record_id in ids:                                         # a collection read again: its members too
            self.filed.pop(record_id, None)
        self.log["queries"] = {k: v for k, v in self.log["queries"].items() if not k.startswith(('["facts"', '["kinds_of"'))}
        return self

    def forked_kind(self, kind, read=None):
        client = self.client.fork()
        ids = kind_ids(client, kind)
        if read is by_kind_record:
            return by_kind_records(client, ids)
        return in_parallel(client, read or full_record, ids)

    def get_forked(self, record_id):
        self.keep(record_id, self.thin_read(self.client.fork(), record_id))

    def kind_counts(self):
        """{kind: how many records the caller can see}: every record's kind, page by page. The core counts links, not records
        by kind, so this is the one way without a core change."""
        if self.counts is None:
            cached = COUNTS.get((self.client_origin(), self.caller)) or counts_on_disk(self.client_origin(), self.caller)
            if cached is not None and time.time() - cached[0] < COUNTS_FOR_S:
                self.counts = cached[1]                  # the counts only feed the report: one pass over the brain per run
            else:
                self.counts = {}
                for record in pages(self.client, {"lim": 500, "max_bytes": 400000}):
                    self.counts[record.get("kind")] = self.counts.get(record.get("kind"), 0) + 1
                COUNTS[(self.client_origin(), self.caller)] = (time.time(), self.counts)
                keep_counts(self.client_origin(), self.caller, self.counts)
        return self.counts

    def client_origin(self):
        return getattr(self.client, "origin", None)


def full_record(client, record_id, missing_ok=False, fact_kinds=None):
    """a record as get_node answers it, every page of its facts, links and grants followed. A plan is never made from a
    partial record: one still cut short stops the install. fact_kinds: only facts of those kinds (a record read by kind is
    planned from its body, links, grants and its substrate facts only; its other facts are history the plan never reads)."""
    first = first_args(record_id, fact_kinds)
    try:
        record = client.call("get_node", dict(first, facts_limit=200, links_limit=LINKS_PAGE))
    except Refused as e:
        if missing_ok and '"status": 404' in str(e):
            return None
        raise
    return follow(client, record, first)


LINKS_PAGE = 1000       # links read a page at a time, as many as the core answers in one (server.py LINKS_MAX): a record
                        # linked from thousands (a collection, a Type) took one call per 200 before, ~195 ms a round trip


def first_args(record_id, fact_kinds=None):
    first = {"id": record_id, "max_bytes": MAX_BYTES}
    if fact_kinds:
        first["fact_kinds"] = fact_kinds
    return first


def follow(client, record, first):
    """the record read on, from the cursors it came back with, to the end of its facts, links and grants (the same pages
    full_record reads after its first call); one still cut short stops the install"""
    for part, cursor_arg, size in (("facts", "facts_before", 200), ("links", "links_after", LINKS_PAGE), ("grants", "grants_after", 200)):
        while record.get(part + "_next") is not None:
            page = client.call("get_node", dict(first, **{cursor_arg: record[part + "_next"], part + "_limit": size, "include": part}))
            record[part] = record.get(part, []) + page.get(part, [])
            record[part + "_next"] = page.get(part + "_next")
    left_out = [x for x in record.get("left_out") or [] if not read_to_the_end(record, x)]
    if "body" not in record or left_out:
        raise SystemExit("record %s came back cut (%s): not planning on a partial read" % (record.get("id"), left_out or "no body"))
    record.pop("left_out", None)
    return record


def only_pages_left(n):
    """a get_nodes answer whole but for more pages of its facts, links or grants: read on from its cursors, not again from
    the start"""
    return "body" in n and all(x.get("name") in ("facts", "links", "grants") and x.get("next") is not None
                               and n.get(x["name"] + "_next") is not None for x in n.get("left_out") or [])


BY_KIND_CHUNK = 50      # get_nodes reads at most 50 records in one call


def by_kind_records(client, ids):
    """records read because of their kind, 50 to a call (get_nodes), WORKERS calls at once; one whose facts, links or grants
    run past the first page, or that came back cut, is read again on its own to its end. The order is kept."""
    chunks = [ids[i:i + BY_KIND_CHUNK] for i in range(0, len(ids), BY_KIND_CHUNK)]
    if ids and not has_get_nodes(client):
        return [r for r in in_parallel(client, by_kind_record, ids) if r is not None]

    def chunk(c, part):
        answer = nodes_split(c, part)
        got = {n["id"]: n for n in answer.get("nodes", [])}
        out = []
        for record_id in part:
            n = got.get(record_id)
            if n is not None and only_pages_left(n) and (n.get("left_out") or any(n.get(k + "_next") is not None for k in ("facts", "links", "grants"))):
                n = follow(c, n, first_args(record_id, "substrate"))
            elif n is None or "body" not in n or n.get("left_out") or any(n.get(k + "_next") is not None for k in ("facts", "links", "grants")):
                n = by_kind_record(c, record_id) if record_id not in (answer.get("missing") or []) else None
            if n is not None:
                n.pop("left_out", None)
            out.append(n)
        return out
    return [r for part in in_parallel(client, chunk, chunks) for r in part if r is not None]


SPLIT_CHUNK = 10        # a chunk the core fails (500, a statement timeout) is asked again 10 ids at a time, then one by one


def nodes_split(c, part):
    """get_nodes on these ids, as by_kind_records and thin_records ask it. A chunk the core fails (HTTP 5xx: one record whose facts
    walk past the 30 s statement timeout, people-plan-500.md) is split, 10 then 1; an id that still fails is left out of the answer
    (neither node nor missing), so the caller reads it with get_node to its end: the same record, never taken as unchanged"""
    try:
        return c.call("get_nodes", {"ids": ",".join(part), "fact_kinds": "substrate", "facts_limit": 200,
                                    "links_limit": 200, "max_bytes": MAX_BYTES})
    except Refused as e:
        if not str(e).startswith("HTTP 5"):
            raise
    if len(part) == 1:
        return {"nodes": [], "missing": []}
    size = SPLIT_CHUNK if len(part) > SPLIT_CHUNK else 1
    answers = [nodes_split(c, part[i:i + size]) for i in range(0, len(part), size)]
    return {"nodes": [n for a in answers for n in a.get("nodes", [])], "missing": [m for a in answers for m in a.get("missing") or []]}


def has_get_nodes(client):
    """whether this brain offers get_nodes (a brain without it is read record by record). Asked once per client; an answer
    that is no answer (a stand-in core that knows no get_nodes) is a no"""
    known = getattr(client, "_has_get_nodes", None)
    if known is not None:
        return known
    try:
        answer = client.call("get_nodes", {"ids": "", "max_bytes": 1})
        known = isinstance(answer, dict)
    except Refused as e:
        known = "no such tool" not in str(e)
    except Exception:                                   # a stand-in that knows no such tool at all
        known = False
    try:
        client._has_get_nodes = known
    except AttributeError:
        pass
    return known


SIZES = {}              # record id -> [kind, bytes, links, facts] of its thin read: where a read phase's bytes sit (logged, no values)


def sized(record):
    """note a thin read's size by kind, without its key or any value"""
    if isinstance(record, dict) and record.get("id"):
        try:                                            # a diagnostic: nothing in it may fail a read
            body = record.get("body")
            body = json.loads(body) if isinstance(body, str) else body
            kind = body.get("kind") if isinstance(body, dict) else None
            SIZES[record["id"]] = [kind[:100] if isinstance(kind, str) else None, len(json.dumps(record)),
                                   len(record.get("links") or []), len(record.get("facts") or [])]
        except Exception:
            pass
    return record


def thin_records(client, ids):
    """[record or None] for each id, read as LiveBrain.thin_read reads one (body, links, grants, substrate facts, every page
    followed), 50 to a get_nodes call, WORKERS calls at once; a record get_nodes answers cut or with more pages is read again on
    its own to its end. A brain with no get_nodes: one get_node a record, WORKERS at once. The order is kept."""
    ids = list(ids)
    if not ids:
        return []
    if not has_get_nodes(client):
        return in_parallel(client, lambda c, i: full_record(c, i, missing_ok=True, fact_kinds="substrate"), ids)
    chunks = [ids[i:i + BY_KIND_CHUNK] for i in range(0, len(ids), BY_KIND_CHUNK)]

    def chunk(c, part):
        answer = nodes_split(c, part)
        got = {n["id"]: n for n in answer.get("nodes", [])}
        missing = set(answer.get("missing") or [])
        out = []
        for record_id in part:
            n = got.get(record_id)
            if n is not None and only_pages_left(n) and (n.get("left_out") or any(n.get(k + "_next") is not None for k in ("facts", "links", "grants"))):
                n = follow(c, n, first_args(record_id, "substrate"))
            elif n is None or "body" not in n or n.get("left_out") or any(n.get(k + "_next") is not None for k in ("facts", "links", "grants")):
                n = None if record_id in missing and n is None else full_record(c, record_id, missing_ok=True, fact_kinds="substrate")
            if n is not None:
                n.pop("left_out", None)
            out.append(n)
        return out
    return [sized(r) for part in in_parallel(client, chunk, chunks) for r in part]


def body_kind(record):
    """a record's body kind as get_node answers the record, or None (no record, a body that is no JSON object, no kind)"""
    body = (record or {}).get("body")
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            return None
    kind = body.get("kind") if isinstance(body, dict) else None
    return kind if isinstance(kind, str) else None


def read_kinds(client, ids):
    """{id: body kind or None} for these ids, read for the kind alone: get_nodes with include body and fields kind, 50 to a
    call, WORKERS calls at once. A node it lists as missing is None; one it does not answer (cut, unread, or a core with no
    get_nodes) is read as thin_read reads it, so the kind is never taken from less than its record"""
    ids = list(ids)
    if not ids:
        return {}
    if not has_get_nodes(client):
        return dict(zip(ids, (body_kind(r) for r in in_parallel(client, lambda c, i: full_record(c, i, missing_ok=True, fact_kinds="substrate"), ids))))

    def chunk(c, part):
        answer = c.call("get_nodes", {"ids": ",".join(part), "include": "body", "fields": "kind", "max_bytes": MAX_BYTES})
        got = {n["id"]: n for n in answer.get("nodes", []) if isinstance(n, dict) and "body" in n and not n.get("left_out")}
        missing = set(answer.get("missing") or [])
        out = []
        for record_id in part:
            if record_id in got:
                out.append((record_id, body_kind(got[record_id])))
            elif record_id in missing:
                out.append((record_id, None))
            else:
                out.append((record_id, body_kind(full_record(c, record_id, missing_ok=True, fact_kinds="substrate"))))
        return out
    chunks = [ids[i:i + BY_KIND_CHUNK] for i in range(0, len(ids), BY_KIND_CHUNK)]
    return dict(pair for part in in_parallel(client, chunk, chunks) for pair in part)


IDS_ONLY = 1            # find's body_bytes for a find whose caller keeps only ids (and at): one byte of each body, not 200
                        # characters; the records are read whole after, by id (People 1.46.23: plan finds 3.1 MB)


def kind_ids(client, kind):
    """the ids of every record of a kind the caller can see, as find answers them, page by page (newest first)"""
    return list(dict.fromkeys(record["id"] for record in pages(client, {"kind": kind, "lim": 200, "body_bytes": IDS_ONLY})))


def members_of(client, collection_id):
    out = client.call("walk", {"node": collection_id, "kind": "in", "dir": "in", "depth": 1, "lim": 500})
    return [r["id"] for r in out.get("results", [])]


def groups_of(client, record_id):
    out = client.call("walk", {"node": record_id, "kind": "member", "dir": "out", "depth": 1, "lim": 200})
    return [r["id"] for r in out.get("results", [])]


# ── The read log: what a plan read, so a later run proves it reads the same (plan once per run) ────────────────────────────

def new_log():
    """ids: {id: fingerprint} of every record read thin (None: missing); full: the same, read whole; kinds: {kind: [ids]} as find
    answered; members / groups: {id: [ids]} as walk answered; queries: {json query: answer} of the narrow reads"""
    return {"ids": {}, "full": {}, "kinds": {}, "members": {}, "groups": {}, "queries": {}}


def fingerprint(record, full=False):
    """what a plan can read of a record, hashed: its rev, body, by, whether it is ended, its grants, links and filing, and its
    facts (thin: only the substrate ones, which is all a thin read holds; full: every fact). A link or a fact moves no rev in the
    core (a node's rev counts body edits), so the rev alone would not say a record is as it was read."""
    if record is None:
        return None
    facts = record.get("facts") or []
    if not full:
        facts = [f for f in facts if isinstance(f.get("body"), dict) and f["body"].get("kind") == "substrate"]
    canon = lambda items: sorted(json.dumps(i, sort_keys=True, default=str) for i in items or [])
    seen = {"id": record.get("id"), "rev": record.get("rev"), "body": record.get("body"), "by": record.get("by"),
            "ended": record.get("ended"), "grants": canon(record.get("grants")), "links": canon(record.get("links")),
            "filed_in": canon(record.get("filed_in")), "grants_hidden": record.get("grants_hidden"),
            "facts": [json.dumps(f, sort_keys=True, default=str) for f in facts]}
    return hashlib.sha256(json.dumps(seen, sort_keys=True, default=str).encode()).hexdigest()


def replay(client, log, caller=None):
    """(LiveBrain, [what differs]): every read in the log made again, in bulk (find for each kind, walk for each collection
    and member list, get_nodes for every record, the narrow queries as they were asked), each answer compared with the log's.
    Empty list: the brain answers every read of the plan as it did then, and the LiveBrain holds exactly those answers."""
    B = LiveBrain(client, caller)
    differ = []

    def same(what, then, now):
        if then != now:
            differ.append(what)

    with concurrent.futures.ThreadPoolExecutor(max(1, min(WORKERS, len(log["kinds"]) + len(log["members"]) + len(log["groups"])))) as pool:
        kinds = {k: pool.submit(lambda k=k: kind_ids(client.fork(), k)) for k in log["kinds"]}
        members = {i: pool.submit(lambda i=i: members_of(client.fork(), i)) for i in log["members"]}
        groups = {i: pool.submit(lambda i=i: groups_of(client.fork(), i)) for i in log["groups"]}
        kinds, members, groups = ({k: f.result() for k, f in d.items()} for d in (kinds, members, groups))
    # the narrow queries again, as they were asked (their records are read below with every other id)
    probe = LiveBrain.__new__(LiveBrain)
    probe.client, probe.caller, probe.records, probe.thin, probe.log = client, B.caller, {}, set(), new_log()
    probe.thin_many = lambda ids: [None for _ in ids]
    for query, then in log["queries"].items():
        q = json.loads(query)
        if q[0] == "since":
            probe.of_kind_since(q[1], q[2])
        elif q[0] == "where":
            probe.of_kind_where(q[1], json.loads(q[2]))
        elif q[0] == "facts":
            probe.installed_facts_at(q[1], q[2])
        elif q[0] == "kinds_of":
            probe.kinds_of(q[1])
        elif q[0] == "broker":
            probe.broker()
    for query, then in log["queries"].items():
        same("query " + query, then, probe.log["queries"].get(query))
    for kind, then in log["kinds"].items():
        same("kind " + kind, then, kinds[kind])
    for i, then in log["members"].items():             # a membership, never an order: every plan reads it as a set
        same("members " + i, sorted(then), sorted(members[i]))
    for i, then in log["groups"].items():
        same("groups " + i, sorted(then), sorted(groups[i]))
    ids = list(log["ids"])
    for record_id, record in zip(ids, thin_records(client, ids)):
        B.thin.add(record_id)
        B.keep(record_id, record)
        same("record " + record_id, log["ids"][record_id], B.log["ids"][record_id])
    full = list(log["full"])
    for record_id, record in zip(full, in_parallel(client, lambda c, i: full_record(c, i, missing_ok=True), full)):
        B.keep(record_id, record, full=True)
        same("record (whole) " + record_id, log["full"][record_id], B.log["full"][record_id])
    for kind, ids in kinds.items():
        B.log["kinds"][kind] = list(ids)
        B.kinds[kind] = [B.records[i] for i in ids if B.records.get(i) is not None]
    for i, held in members.items():
        B.filed[i], B.log["members"][i] = list(held), list(held)
    for i, held in groups.items():
        B.groups[i], B.log["groups"][i] = list(held), list(held)
    B.log["queries"] = dict(probe.log["queries"])
    return B, differ


def by_kind_record(client, record_id):
    """a record read because of its kind: what the plan reads of it (its body, links, grants, and substrate facts)"""
    return full_record(client, record_id, fact_kinds="substrate")


def read_to_the_end(record, left_out):
    """a list cut short in the first answer, then read page by page to its end above, is no longer left out"""
    return left_out.get("name") in ("facts", "links", "grants") and left_out.get("next") is not None \
        and record.get(left_out["name"] + "_next") is None


def since_ids(client, kind, since):
    """the ids of a kind's records written at or after `since` (an ISO time, the core's own clock: node.at, set on every write):
    find newest-written first (order at), page by page, until a page reaches past `since`; a page that is not in that order (a
    core that does not sort by at) is read to the end, so this never answers fewer than the records written since"""
    ids, cursor = [], None
    while True:
        page = client.call("find", dict({"kind": kind, "order": "at", "lim": 200, "body_bytes": IDS_ONLY}, **({"cursor": cursor} if cursor else {})))
        results = page.get("results", [])
        ordered = all(isinstance(r.get("at"), str) for r in results) and all(
            results[i]["at"] >= results[i + 1]["at"] for i in range(len(results) - 1))
        ids += [r["id"] for r in results if not (ordered and r["at"] < since)]
        cursor = page.get("cursor")
        if not cursor or not results or (ordered and results[-1]["at"] < since):
            return ids


def as_obj(body):
    """a find result's body as an object: find answers JSON text or an object"""
    if isinstance(body, dict):
        return body
    try:
        out = json.loads(body or "{}")
    except ValueError:
        return {}
    return out if isinstance(out, dict) else {}


def pages(client, arguments):
    """every result of a find, cursor by cursor"""
    cursor = None
    while True:
        page = client.call("find", dict(arguments, **({"cursor": cursor} if cursor else {})))
        yield from page.get("results", [])
        cursor = page.get("cursor")
        if not cursor or not page.get("results"):
            return


def in_parallel(client, read, ids):
    """read(client, id) for every id, WORKERS at a time, each worker on a client of its own; the order is kept"""
    local = threading.local()

    def one(record_id):
        if not hasattr(local, "client"):
            local.client = client.fork()
        return read(local.client, record_id)

    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        return list(pool.map(one, ids))


# ── Writing ────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def tools_cache(origin):
    host = urllib.parse.urlsplit(origin).netloc.replace(":", "_") or "brain"
    return os.path.join(os.path.expanduser("~/.cache/vexa-pkg"), "tools-%s.json" % host)


def core_build(origin):
    """the core's build as /readyz says it (code_step, schema), or None when it does not answer: then nothing is kept or reused"""
    try:
        with urllib.request.urlopen(origin + "/readyz", timeout=10) as response:
            ready = json.loads(response.read(65536))
        build = [ready.get("code_step"), ready.get("schema")]
        return build if all(isinstance(x, int) for x in build) else None
    except Exception:
        return None


def batch_ops(tool):
    """the ops the core's batch tool names in its input schema (ops.items.properties.op.enum), or None when it names none"""
    schema = ((((tool or {}).get("inputSchema") or {}).get("properties") or {}).get("ops") or {}).get("items") or {}
    enum = ((schema.get("properties") or {}).get("op") or {}).get("enum")
    return set(enum) if isinstance(enum, list) else None


def offers_install(client):
    """True when this core has the install op (S7, brainroll6.3 on). A core before it (6.2: no such op, it answers 400)
    lands on "all" from a person's batch as it is, so pkg sends the op only where the core lists it; a client that read no
    op list (a stand-in core) is taken to have it."""
    ops = getattr(client, "batch_ops", None)
    return ops is None or "install" in ops


class Held(Refused):
    """nothing was written: a node is already at a key the batch creates"""


def write_batch(client, ops, dry_run=False, install=False, retried=False):
    """The ops as ONE batch, as the caller: all or none, every check of the core. The request id is the sha256 of the exact
    bytes sent, so the same batch sent twice lands once. install: the batch is a package's install, its first op
    {"op": "install"} (S7: the core lets a member of the operator's group write undeclared kinds and land on "all" only
    there); the answer's results are the plan's ops' own, that op's answer left out."""
    install = install and offers_install(client)
    ops = [{"op": "install"}] + list(ops) if install else ops
    sent = json.dumps(ops, ensure_ascii=False, separators=(",", ":")).encode()
    digest = hashlib.sha256(sent).hexdigest()
    arguments = {"ops": json.loads(sent)}
    if dry_run:
        if "dry_run" not in client.batch_takes:
            raise SystemExit("this brain's batch has no dry_run")
        arguments["dry_run"] = True                              # a dry run keeps nothing, so it needs no request id
    elif "request_id" in client.batch_takes:
        arguments["request_id"] = "sha256-" + digest
    try:
        answer = client.call("batch", arguments)
    except Refused as no:                                # the schema was kept from an earlier read (capabilities()): when the core
        said = str(no)                                   # refuses an argument or op it named then, read it once more and send again
        if retried or not hasattr(client, "capabilities") or not any(w in said for w in ("dry_run", "request_id", "install", "unknown", "Invalid")):
            raise
        client.capabilities(fresh=True)
        return write_batch(client, ops[1:] if install else ops, dry_run, install, retried=True)
    first = ((answer or {}).get("results") or [None])[0] if isinstance(answer, dict) and isinstance(answer.get("results"), list) else None
    if install and isinstance(first, dict) and first.get("installing") is True:   # the install op's own answer; a keyed create that
        answer = dict(answer, results=answer["results"][1:])                      # met a node answers that alone, and is kept
    results = (answer or {}).get("results") or []
    clash = [r for r in results if isinstance(r, dict) and r.get("existing") and not r.get("replayed")]
    if clash:                                                    # a keyed create met a node already there: the core rolled it all back
        node = next((op for op in ops if op.get("op") == "node"), {})
        raise Held("nothing was written: a node at a planned key (first: %s) is already held by %s, which this caller %s" % (
            node.get("key"), clash[0].get("id"), "cannot read (no grant left on it)" if clash[0].get("rev") is None else "already has"))
    return {"sha256": digest, "ops": len(ops) - bool(install), "bytes": len(sent), "dry_run": dry_run,
            "request_id": arguments.get("request_id"), "answer": answer}


def reason(e):
    """the core's own reason word on a refusal (its answer's "reason": lock_wait, bound, apply_conflict…), or None"""
    try:
        answer = json.loads(str(e))
    except ValueError:
        return None
    return answer.get("reason") if isinstance(answer, dict) else None


def bound(e):
    """True when the core refused a batch for running past its transaction bound (503, reason "bound": "retry smaller")"""
    text = str(e)
    return "bound" in text and ("503" in text or "retry smaller" in text)


RETRY_REASONS = ("deadlock", "lock_wait")   # the core's 503s that mean "another write ran at the same time: retry" (server.py)
RETRY_WAIT = 3                              # seconds before that one retry (tuning)


def write_retrying(client, ops, dry_run=False, install=False, sleep=time.sleep):
    """write_batch, sent once more after RETRY_WAIT when the core answers a deadlock or a brain-wide lock wait: both say another
    write held what this one needed and the core rolled this one back whole. One retry only; then the refusal stands. The request
    id is the bytes' sha256, so a batch that did land is never written twice"""
    try:
        return write_batch(client, ops, dry_run, install)
    except Refused as e:
        if reason(e) not in RETRY_REASONS:
            raise
    sleep(RETRY_WAIT)
    return write_batch(client, ops, dry_run, install)


EVERYONE = "00000000-0000-0000-0000-000000000001"   # the core's "all" holder (install.EVERYONE)


def unpublish(op):
    """an op that only ends "all"'s see on a record (install.unpublish_superseded, on a superseded PackageRelease). It narrows who
    sees and nothing in the install reads it. Ending a see makes the core take the record's whole body out of the holder's search
    entries (core/sql/12-search.sql, search_grant), and a release's body is its package's files: tens of seconds an op, so a batch
    holding several ran past the core's bound and write_bounded halved it down to one op a batch (base, 17 Dec 2026: 662 s)"""
    return op.get("op") == "unlink" and op.get("src") == EVERYONE and op.get("kind") in ("see", 2)


def deferred(ops, tail=None):
    """(the ops without the unpublish ones, the tail moved to match, the unpublish ones): those go after the install, write_after"""
    later = [op for op in ops if unpublish(op)]
    if tail is not None:
        tail -= sum(1 for op in ops[:tail] if unpublish(op))
    return [op for op in ops if not unpublish(op)], tail, later


def write_after(client, ops, install=False, sleep=time.sleep):
    """the unpublish ops, written after the install and after its lock is let go, ONE op a batch so each fits the core's bound
    alone (write_bounded), each retried once on a deadlock or lock wait. A link already gone (404) is what was asked. Never
    raises: {"ops", "written", "gone", "failed": [why]}. One that failed is ended by the package's next install, which reads the
    grants again (install.unpublish_superseded); until then that older release stays seen by all, as before this install"""
    out = {"ops": len(ops), "written": 0, "gone": 0, "failed": []}
    for op in ops:
        try:
            write_bounded(client, [op], False, install, sleep=sleep)
            out["written"] += 1
        except Refused as e:
            if reason(e) == "not_found" or "no such link" in str(e):
                out["gone"] += 1
            else:
                out["failed"].append("%s: %s" % (op.get("dst"), str(e)[:160]))
        except (OSError, Deadline) as e:
            out["failed"].append("%s: %s: %s" % (op.get("dst"), type(e).__name__, str(e)[:160]))
    return out


def write_bounded(client, ops, dry_run=False, install=False, tail=None, wait=10, sleep=time.sleep):
    """write_batch, done as the core's "bound" answer asks: once more later, then smaller. ops[tail:] (the release, the Installed
    record and its fact) always go last and together, so a package is never marked installed before its parts are written; the
    parts before it are halved until each fits. A part written and a later part refused leaves no false Installed record: the
    next install plans only what is still missing. The answer's results are every op's, in order, as one batch's would be."""
    try:
        return write_retrying(client, ops, dry_run, install, sleep)
    except Refused as e:
        if dry_run or not bound(e):
            raise
    sleep(wait)
    try:
        return write_retrying(client, ops, dry_run, install, sleep)
    except Refused as e:
        if not bound(e):
            raise
    tail = len(ops) if tail is None else tail
    head, last = ops[:tail], ops[tail:]
    if len(head) < 2 and not (head and last):
        raise Refused("the batch of %d ops runs past the core's bound even alone: %s" % (len(ops), ops[:1]))
    results, done = [], []

    def part(chunk):
        written = write_bounded(client, chunk, False, install, None, wait, sleep)
        results.extend(((written.get("answer") or {}).get("results") or [None] * len(chunk)))
        done.append(written)

    if len(head) > 1:
        half = len(head) // 2
        part(head[:half])
        part(head[half:])
    elif head:
        part(head)
    if last:
        part(last)
    final = done[-1]
    return dict(final, ops=sum(d["ops"] for d in done), bytes=sum(d["bytes"] for d in done), parts=len(done),
                answer=dict(final.get("answer") or {}, results=results))


# ── After the write: read back exactly what was written ─────────────────────────────────────────────────────────────────────

def op_record(op, caller):
    """the id of the record an op leaves its mark on, as get_node shows it: a node's or an edit's own id; a grant (see,
    change) on its target; a filing (in) on its source (filed_in); any other link (the landing) on its target; a fact: none
    (the batch's own answer says it was taken, all or none)"""
    kind = op.get("op")
    if kind == "node":
        return space_key_id(op["space"], op["key"]) if op.get("space") else key_id(caller, op["key"])
    if kind in ("edit", "end", "unend"):
        return op["id"]
    if kind in ("link", "unlink"):
        return op["src"] if op.get("kind") == "in" else op["dst"]
    return None


def expected_bodies(ops, body_of, caller):
    """{record id: the body it holds once ops are written}: a node's body; an edit's, applied (body, set, unset) to the body
    before (body_of(id): the body the plan read), in order"""
    out = {}
    for op in ops:
        if op.get("op") == "node":
            out[op_record(op, caller)] = op["body"] if isinstance(op["body"], str) else json.dumps(op["body"], ensure_ascii=False)
        elif op.get("op") == "edit":
            before = out.get(op["id"])
            if before is None:
                before = body_of(op["id"])
            parsed = json.loads(before) if isinstance(before, str) else dict(before or {})
            if "body" in op:
                parsed = json.loads(op["body"]) if isinstance(op["body"], str) else dict(op["body"])
            parsed.update(op.get("set", {}))
            for field in op.get("unset", []):
                parsed.pop(field, None)
            out[op["id"]] = json.dumps(parsed, ensure_ascii=False)
    return out


def read_back(client, ops, bodies, caller):
    """the written ops checked against the brain as it now answers, every record they touched read once, in bulk: each node
    and edit holds the body it was written with (and an edit a rev past the one it stated), each end ended and each unend live,
    each grant and filing and landing there and each unlink gone. A fact is the batch's own answer's (the core took the batch
    whole). Returns {"ops", "records", "differ": [why]}: differ empty when every op reads back as written."""
    def same(a, b):
        try:
            return (json.loads(a) if isinstance(a, str) else a) == (json.loads(b) if isinstance(b, str) else b)
        except ValueError:
            return a == b

    marked = [(op, op_record(op, caller)) for op in ops if op.get("op") != "install"]
    ids = list(dict.fromkeys(i for _, i in marked if i))
    held = dict(zip(ids, thin_records(client, ids)))
    differ = []
    for op, record_id in marked:
        kind = op.get("op")
        if record_id is None:
            continue
        record = held.get(record_id)
        what = "%s %s" % (kind, record_id)
        if record is None:
            differ.append(what + ": not to be read")
            continue
        if kind in ("node", "edit"):
            if not same(record.get("body"), bodies.get(record_id)):
                differ.append(what + ": its body is not the one written")
            elif kind == "edit" and isinstance(op.get("rev"), int) and isinstance(record.get("rev"), int) and record["rev"] <= op["rev"]:
                differ.append(what + ": its rev did not move past %s" % op["rev"])
        elif kind == "end" and not record.get("ended"):
            differ.append(what + ": not ended")
        elif kind == "unend" and record.get("ended"):
            differ.append(what + ": still ended")
        elif kind in ("link", "unlink"):
            link = op.get("kind")
            if link in ("see", "change"):
                kinds = {"see", "change"} if link == "see" and kind == "link" else {link}
                there = any((g.get("holder") or g.get("src")) == op["src"] and g.get("kind") in kinds for g in record.get("grants") or [])
            elif link == "in":
                there = op["dst"] in ({f.get("dst") for f in record.get("filed_in") or []}
                                      | {l.get("id") for l in record.get("links") or [] if l.get("kind") == "in" and l.get("dir") == "out"})
            elif link == "member":                      # get_node lists no link below kind 100: the source's own member links, walked
                there = op["dst"] in groups_of(client, op["src"])
            else:
                there = any(l.get("id") == op["src"] and str(l.get("kind")) == str(link) and l.get("dir") == "in"
                            for l in record.get("links") or [])
            if there != (kind == "link"):
                differ.append("%s %s -%s-> %s: %s" % (kind, op["src"], link, op["dst"], "not there" if kind == "link" else "still there"))
    return {"ops": len(marked), "records": len(ids), "differ": differ}
