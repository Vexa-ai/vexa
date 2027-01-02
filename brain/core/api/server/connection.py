"""One connection: a request is read from it, and what came out is sent.

A thread belongs to it for as long as it is worked at. Who waits for something new, or listens to somebody else's stream, gives the thread back and keeps the socket.
"""

import contextlib
import re
import socket
import sys
import threading
import time
from http.client import responses
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote

from core.api.changes.wait import Waits
from core.api.request import fault, outside, room, time_limit
from core.api.request.forms import Open, Page, Request
from core.api.request.refusal import BUSY, Refusal
from core.api.server import answer, places, request
from core.api.server.arguments import invalid

SILENT = 30                                 # seconds for one wait at the other side
BODY_SECONDS, BODY_A_SECOND = 5, 64 * 1024  # for the whole body: so long, and longer by what may come; a large file over a slow line has two minutes
SEND_SECONDS = 2                            # for one send on a connection that has no thread of its own: whoever sends there has others to serve
PIECE = 256 * 1024                          # of a body, read or sent in one go
SHORT = 16 * 1024                           # an answer the connection takes at once, however slow the line
THROWN_AWAY, THROWN_SECONDS = 8 << 20, 5    # so much of a body nobody wants is still read, and so long: a connection cut in the middle would lose the refusal
ALWAYS_ANSWERED = ("/healthz", "/readyz")   # however much is going on: the machine must see that this process is busy, and not dead

LENGTH, THROUGH_EDGE = r"[0-9]{1,12}", "cf-connecting-ip"

STAY_OPEN: set = set()                      # sockets that stay open when their thread goes: whoever took one over closes it
OPEN = threading.Lock()


class Listener(ThreadingHTTPServer):
    """One port. Each connection brings one request, and gets a thread for as long as it is worked at."""
    daemon_threads, request_queue_size = True, 256

    def __init__(self, address, site):
        super().__init__(address, Connection)
        self.site = site

    def shutdown_request(self, request):
        with OPEN:
            if request in STAY_OPEN: return STAY_OPEN.discard(request)
        super().shutdown_request(request)

    def handle_error(self, request, client_address): pass       # the client is gone. A fault of ours was said where it was


class Connection(BaseHTTPRequestHandler):
    timeout = SILENT
    waits = stays_open = who = None
    turn = None                             # is set when this one, which waited, has its place
    listens, left = False, 0                # it only listens to a stream; bytes of the body that are not read yet
    answered = False                        # a short answer goes out now: it is in the hands of the system at once, however slow the line

    def _any(self):
        self._begins()
        said = self.headers.get("content-length", "")
        self.left = int(said) if re.fullmatch(LENGTH, said) else 0
        try: self._answer(self._handled() if places.takes_a_place(self, at_once=self._asks_the_machine()) else Refusal(503, *BUSY))
        finally:
            room.keeps(0)
            places.leaves(self)

    do_GET = do_POST = do_PUT = do_DELETE = do_OPTIONS = _any

    def _begins(self):
        self.answered = False
        self.number, self.began, self.name = outside.outside().chance(8).hex(), time.monotonic(), "nowhere"
        self.request_of = Request(self.number, self.server.site, self.command or "GET", "", "/", {}, {}, {}, b"", "", False)     # until it is read: a refusal needs one

    def _asks_the_machine(self): return self.server.site == "main" and self.path in ALWAYS_ANSWERED and THROUGH_EDGE not in self.headers

    def _enter(self, who):
        if not self._asks_the_machine(): places.is_known(self, who)
        room.answers(who)

    def _handled(self):
        try: self.request_of = self._read()
        except Refusal as no: return no
        if self.command == "OPTIONS" and answer.FOR_EVERY_PAGE.match(self.request_of.path):                             # a browser asks before it sends
            return Page(b"", "text/plain", 204, {"Access-Control-Allow-Methods": "GET, POST", "Access-Control-Allow-Headers": "Content-Type, Authorization"})
        with contextlib.ExitStack() as self.until_done:                     # the room for the body is given back when the function is done with it
            self.name, given = request.handle(self.request_of, self._body, self._open, self._enter)
        return given

    def _answer(self, given):
        if self.stays_open and self.stays_open.begun: return self.stays_open.close() if given is not None else None      # its head is out: nothing else can be said there
        if isinstance(given, Waits):
            if places.waits_for_news(self):
                self.waits = given
                return
            given = places.too_much(self)       # nobody ever looked for it, so it holds nothing
        self._send(given)
        self._throw_away()

    # ---- reading

    def _read(self) -> Request:
        headers = {}
        for name, value in self.headers.items():
            if name.lower() in headers: raise invalid("The header %s stands there twice." % name)
            headers[name.lower()] = value
        if "transfer-encoding" in headers or not re.fullmatch(LENGTH, headers.get("content-length", "0")): raise invalid("Say in Content-Length how long the body is.")
        path, _, query = self.path.partition("?")
        if not path.startswith("/") or "\0" in unquote(self.path): raise invalid("This is not an address.")
        try: query = parse_qs(query, keep_blank_values=True, max_num_fields=200)
        except ValueError: raise invalid("There is too much in this address.") from None
        cookies = {}
        for part in headers.get("cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            cookies.setdefault(name, value)
        through_edge = headers.get(THROUGH_EDGE)
        return Request(self.number, self.server.site, self.command, _host(headers.get("host", "")), path, query, headers, cookies, b"",
                       through_edge or self.client_address[0], through_edge is None)

    def _body(self, most, file):
        """The time for the work begins when all of it is there."""
        if self.left > most:
            say = "A file has at most %d bytes." if file else "At most %d bytes are taken here in one request. Send it in parts, each no longer than that."
            raise Refusal(413, "too_big", say % most, most=most)
        self.until_done.enter_context(room.room_for(self.who, self.left, file))
        pieces, until = [], time.monotonic() + BODY_SECONDS + most / BODY_A_SECOND
        while self.left:
            self.connection.settimeout(max(0.1, min(SILENT, until - time.monotonic())))
            try: piece = self.rfile.read1(min(self.left, PIECE)) if time.monotonic() < until else b""
            except OSError: piece = b""
            if not piece: raise invalid("The body did not come whole, or came too slowly.")
            pieces.append(piece)
            self.left -= len(piece)
        self.connection.settimeout(SILENT)
        time_limit.begin()
        return b"".join(pieces)

    def _throw_away(self):
        if self.left > THROWN_AWAY: return
        until = time.monotonic() + THROWN_SECONDS
        try:
            while self.left and time.monotonic() < until:
                self.connection.settimeout(SEND_SECONDS)
                self.left -= len(self.rfile.read1(min(self.left, PIECE))) or self.left
        except OSError: pass        # whoever sent it is gone, and the connection is closed next

    # ---- sending

    def _send(self, given):
        """Sends the whole answer, and writes the one line in the log."""
        status, request = 0, self.request_of
        try:
            if isinstance(given, Refusal): given = answer.refused(request, given)
            try: reply = answer.reply(request, given)
            except Exception as error:
                fault.say_fault(self.name, error, self.number)
                reply = answer.reply(request, answer.refused(request, answer.FAULT))
            room.keeps(len(reply.body) if isinstance(reply.body, bytes) else 0)
            self.listens = isinstance(given, Page) and given.type == answer.STREAM
            self.answered = isinstance(reply.body, bytes) and len(reply.body) <= SHORT
            self.connection.sendall(_head(reply.status, reply.headers))
            for piece in _pieces(reply.body): self.connection.sendall(piece)
            status = reply.status
        except OSError: pass                                    # the client is gone
        except Exception as error:                              # in the middle of a stream: the answer is cut
            fault.say_fault(self.name, error, self.number)
            _cut(self.connection)
        finally:
            if hasattr(getattr(given, "body", None), "close"): given.body.close()       # a stream lets go of what it reads
            self._noted(status)

    def _noted(self, status):
        fault.say_request(self.name, status, (time.monotonic() - self.began) * 1000, self.number)

    def send_error(self, code, message=None, explain=None):
        """What http.server refuses by itself: a first line that is none, a method nobody has."""
        self.close_connection = True
        self._begins()
        self._send(Refusal(405, "not_this_way", "This method is not known here.") if code == 501 else invalid("This request cannot be read."))

    def log_message(self, form, *what): pass                    # an address has ids in it: fault.say_request writes the one line

    # ---- without a thread

    def _open(self) -> Open:
        self.stays_open = StaysOpen(self)
        return Open(self.stays_open.begin, self.stays_open.write, self.stays_open.close)

    def finish(self):
        """The thread's last act: from here on the request that waits is another's."""
        super().finish()
        if self.waits is None: return
        with OPEN: STAY_OPEN.add(self.connection)
        self.waits.hand_over(self._answer_later)

    def _answer_later(self, given):
        """A short answer goes out on the thread of whoever found it. A longer one gets a thread, and with it the time a slow line needs."""
        short = isinstance(getattr(given, "body", b""), bytes) and len(getattr(given, "body", b"")) <= SHORT
        if not short and places.comes_back(self):
            try: return threading.Thread(target=self._send_later, args=(given, SILENT), daemon=True, name="answer").start()
            except RuntimeError: pass           # none can begin. Unless it is sent here, its place is never given back
        self._send_later(given, SEND_SECONDS)

    def _send_later(self, given, seconds):
        try:
            self.connection.settimeout(seconds)
            self._send(given)
        finally:
            places.heard_it(self)
            _close(self.connection)


class StaysOpen:
    """An answer that stays open after its function has returned: the form Open. From any thread."""

    def __init__(self, connection): self.of, self.begun, self.closed, self.lock = connection, False, False, threading.Lock()

    def begin(self, type):
        self.of.connection.settimeout(SEND_SECONDS)
        with OPEN: STAY_OPEN.add(self.of.connection)
        self.begun = True
        self.write(_head(200, answer.reply(self.of.request_of, Page(iter(()), type)).headers))

    def write(self, content) -> bool:
        with self.lock:
            if self.closed: return False
            try: self.of.connection.sendall(content)
            except OSError: return False
        return True

    def close(self):
        with self.lock:
            if self.closed: return
            self.closed = True
        _close(self.of.connection)
        self.of._noted(200)


def _head(status, headers) -> bytes:
    lines = ["HTTP/1.0 %d %s" % (status, responses.get(status, "")), *("%s: %s" % one for one in headers), "Connection: close"]
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")


def _pieces(body):
    if not isinstance(body, bytes): return body
    return (body[start:start + PIECE] for start in range(0, len(body), PIECE))


def _cut(connection):
    """No good ending: where no length was said, a connection that closes means that all has come. So the other side is told of an error."""
    connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"".join(number.to_bytes(4, sys.byteorder) for number in (1, 0)))     # on, 0 seconds: a reset
    connection.close()


def _close(connection):
    try: connection.shutdown(2)
    except OSError: pass            # the other side closed it first
    connection.close()


def _host(said):
    """Small letters, without the port."""
    return re.sub(r":[0-9]*$", "", said.strip().lower())

