"""One HTTP request and its whole answer, bounded in time and in size."""
import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from http.client import HTTPException

USER_AGENT = "pkg/1"
ANSWER_MAX = 128 << 20    # bytes of one answer, as it is sent and unzipped
AT_ONCE = 6               # requests to the brain at the same time, from all threads of a command


class Deadline(Exception):
    """An answer that began and did not end by its deadline: the brain may have done the work"""


class NotSent(Exception):
    """A request that found no free place by its deadline: nothing was sent"""


class Unparsed(Exception):
    """An answer that cannot be read as it was sent"""


class AsItIs(urllib.request.HTTPErrorProcessor):
    """Every answer is handed back as it came, an error and a redirect too. Nothing is followed: a request carries a credential, and
    that goes to no address but the one it was meant for."""
    def http_response(self, request, response):
        return response

    https_response = http_response


HERE = ("127.0.0.1", "localhost", "::1")
OPENER = urllib.request.build_opener(AsItIs)
STRAIGHT = urllib.request.build_opener(AsItIs, urllib.request.ProxyHandler({}))      # a proxy would get what goes to this machine unencrypted
OPEN_NOW = threading.BoundedSemaphore(AT_ONCE)
ASKED, ASKED_LOCK = [], threading.Lock()      # (began, ended, route, bytes that came) of each request this process sent


def http(method, url, body=None, headers=None, form=False, timeout=120, resend=None):
    """(status, headers, bytes), whatever the status. Only the network is tried again here, up to three times: a request that never
    connected, and one that is safe to send twice (`resend`; a GET unless told otherwise). `timeout` is for one whole try."""
    resend = (method == "GET") if resend is None else resend
    headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip", **(headers or {})}   # a brain zips a long answer
    data = None
    if body is not None and form:
        data = urllib.parse.urlencode(body).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    opener = STRAIGHT if urllib.parse.urlsplit(url).hostname in HERE else OPENER
    for attempt in (1, 2, 3):
        end = time.monotonic() + timeout          # one deadline for the whole answer, its wait for a free place too: a body that trickles in ends too
        try:
            if not OPEN_NOW.acquire(timeout=timeout):
                raise NotSent("not sent: no free place for a request to %s by its deadline" % urllib.parse.urlsplit(url).path)
            try:
                return sent(opener, request, max(0.001, end - time.monotonic()), end, url)
            finally:
                OPEN_NOW.release()
        except (urllib.error.URLError, OSError, Deadline, HTTPException, Unparsed) as e:   # Unparsed: a zipped body cut or added to
            if attempt == 3 or not (resend or never_connected(e)):
                if isinstance(e, HTTPException):       # its text holds what the server sent
                    raise Unparsed("the answer broke off, or is not one of HTTP (%s)" % type(e).__name__) from None
                raise                                   # a write that may have reached the brain is never sent twice from here
        time.sleep(2 * attempt)                         # outside the clause: a command stopped here does not print what it caught


def sent(opener, request, timeout, end, url):
    """(status, headers, the body unzipped) of one try, which is kept in ASKED whether it ends whole or not"""
    began, came = time.monotonic(), b""
    try:
        with opener.open(request, timeout=timeout) as response:
            came = read_by(response, end, url)
            return response.status, dict(response.headers), unzipped(response.headers, came)
    finally:
        with ASKED_LOCK:
            ASKED.append((began, time.monotonic(), urllib.parse.urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1], len(came)))


def asked(since=0):
    """(requests, KB that came, rounds, (seconds, route) of the slowest) of the requests sent from the since-th on. A round is a
    request that begins after every earlier one has ended: the waits that follow each other, whatever ran beside them."""
    with ASKED_LOCK:
        some = sorted(ASKED[since:])
    rounds, ended = 0, None
    for began, end, _, _ in some:
        rounds += ended is None or began >= ended
        ended = end if ended is None else max(ended, end)
    slowest = max(((end - began, route) for began, end, route, _ in some), default=(0.0, "none"))
    return len(some), sum(size for *_, size in some) >> 10, rounds, slowest


def never_connected(e):
    """True only when the request cannot have reached the server: the connection was refused or the name did not resolve"""
    reason = getattr(e, "reason", e)
    return isinstance(reason, (ConnectionRefusedError, socket.gaierror))


def unzipped(headers, body):
    """The body as sent, unzipped when the answer says it is zipped; one that unzips to more than ANSWER_MAX is never held whole, and
    one that is cut before its end, or has anything after it, is not taken as a whole answer"""
    if (headers.get("Content-Encoding") or "").strip().lower() == "gzip" and body:
        unzip = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            out = unzip.decompress(body, ANSWER_MAX)
        except zlib.error as error:
            raise Unparsed(str(error)) from error
        if unzip.unconsumed_tail:
            raise Unparsed("the answer unzips past %d bytes" % ANSWER_MAX)
        if not unzip.eof or unzip.unused_data:
            raise Unparsed("the zipped answer is cut before its end, or more follows it")
        return out
    return body


def read_by(response, end, url):
    """The whole body by the monotonic time `end`, or Deadline. read1 returns what one read brings, so a body that trickles in is seen"""
    held, size = [], 0
    while True:
        if time.monotonic() > end:
            raise Deadline("no whole answer from %s by its deadline" % urllib.parse.urlsplit(url).path)
        more = response.read1(1 << 16)
        if not more:
            return b"".join(held)
        held.append(more)
        size += len(more)
        if size > ANSWER_MAX:
            raise Unparsed("the answer is longer than %d bytes" % ANSWER_MAX)
