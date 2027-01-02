"""feed.py · stream calls: one upstream WebSocket per (connection, owner, arguments), any number of readers.
Nothing here is written for one Connection.

* A feed opens the socket at the stream call's path on the Connection's one host (wss, the address checked and pinned as every
  call's is), with the owner's own key in the Connection's key header (else `Authorization: Bearer`), never in the URL.
* It sends the call's one opening message. A call may declare `first`, what the answer to it must hold: then on every socket no
  message is kept until one holds all of it, what came before is gone, and a socket closes when the answer holds something else or
  none comes within ANSWER_SECONDS. No other message is read. Each message that arrives is kept as one line with a replay
  mark (1, 2, 3, …), in this process's memory only, at most LINES_MAX lines a feed, oldest out first. Nothing from a feed is
  written to disk, a store or a log.
* A second stream call for the same feed joins it. A feed with no reader for LINGER_SECONDS closes and its memory goes. At most
  FEEDS_MAX feeds at once; one more is refused.
* Every RECHECK_SECONDS the feed's `still_ok()` is asked again (its Grant still checks); on "no" the socket closes and every
  reader is dropped. A lost socket reconnects with backoff (1 s doubling to 30 s).
* The client is a minimal RFC 6455 client on the standard library: text frames,
  fragmentation, ping/pong, close. Errors never carry the key, a URL or a frame.

One file, longer than most: the socket, the feed on it and the count of both end together, and a reader must see that none outlives the others.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import select
import socket
import ssl
import struct
import threading
import time
from collections import deque
from typing import Any, Callable, Optional

from ..outside import address as ssrf

LINGER_SECONDS = 30.0                   # a feed without a reader stays so long, so that one who comes back at once finds it
RECHECK_SECONDS = 15.0                  # how often it is asked whether its Grant still holds: so late one that was taken back ends it
FEEDS_MAX = 200                         # open at once in this process, each with a thread and a socket of its own. One more is refused
LINES_MAX = 5000                        # kept of one feed for who comes back; then the oldest goes
FRAME_MAX = 4 * 1024 * 1024             # bytes of one message, all its parts together. A longer one ends the connection
BACKOFF_MAX = 30.0                      # seconds: a socket that is down is tried again after 1, 2, 4 and so on, and never later than this
ANSWER_SECONDS = 10.0                   # within these the service says yes to the first message, or the connection counts as broken
TICK = 0.25                             # seconds between two looks: how late a line, or an end, is seen at most
_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class WSError(Exception):
    """a socket failure; the message is a fixed word, never a key, URL or frame."""


class Full(Exception):
    """FEEDS_MAX feeds are open: no new feed."""


def _holds(message: Any, pointer: str, value: Any) -> bool:
    """the message has this value at the pointer; a whole number and its digits as a string are one value"""
    for step in pointer.split("/")[1:]:
        if isinstance(message, list) and step.isdecimal() and int(step) < len(message):
            message = message[int(step)]
        elif isinstance(message, dict) and step in message:
            message = message[step]
        else:
            return False
    plain = [str(v) if isinstance(v, int) and not isinstance(v, bool) else v for v in (message, value)]
    return type(plain[0]) is type(plain[1]) and plain[0] == plain[1]


def answers(text: str, first: list) -> bool:
    """True when the message holds all of `first`. The first pair tells the answer from other messages: when that one holds and
    another does not, the service opened something else, and the socket ends."""
    try:
        message = json.loads(text)
    except (ValueError, RecursionError):
        return False
    if not _holds(message, *first[0]):
        return False
    if not all(_holds(message, pointer, value) for pointer, value in first[1:]):
        raise WSError("other_answer")
    return True


class Client:
    """One client WebSocket over TLS to a checked, pinned address. `connect` sends the key in a header only."""

    def __init__(self, sock) -> None:
        self.sock = sock
        self._parts: list[bytes] = []
        self._buf = b""

    @classmethod
    def connect(cls, host: str, path: str, header: str, key: str, timeout: float = 10.0, resolver=None) -> "Client":
        try:
            ips = ssrf.revalidate_at_connect(host, resolver)
        except ssrf.SSRFError:
            raise WSError("private_address") from None
        raw = None
        try:
            raw = sock = socket.create_connection((ips[0], 443), timeout=timeout)
            sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
            nonce = base64.b64encode(os.urandom(16)).decode()
            req = ("GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n%s: %s\r\n\r\n") % (path, host, nonce, header, key)
            sock.sendall(req.encode("latin-1"))
            head = b""
            while b"\r\n\r\n" not in head:
                chunk = sock.recv(4096)
                if not chunk or len(head) > 65536:
                    raise WSError("handshake")
                head += chunk
        except (OSError, UnicodeEncodeError, WSError) as e:
            if raw is not None:
                sock.close()
            raise e if isinstance(e, WSError) else WSError("unreachable") from None
        top, _, rest = head.partition(b"\r\n\r\n")
        lines = top.decode("latin-1").split("\r\n")
        hdrs = {ln.split(":", 1)[0].strip().lower(): ln.split(":", 1)[1].strip() for ln in lines[1:] if ":" in ln}
        want = base64.b64encode(hashlib.sha1((nonce + _GUID).encode(), usedforsecurity=False).digest()).decode()
        if not lines[0].startswith("HTTP/1.1 101") or hdrs.get("sec-websocket-accept") != want:
            try:
                sock.close()
            except OSError:
                pass
            raise WSError("refused")
        c = cls(sock)
        c._buf = rest
        return c

    def _read(self, n: int) -> bytes:
        while len(self._buf) < n:
            try:
                chunk = self.sock.recv(max(4096, n - len(self._buf)))
            except OSError:
                raise WSError("lost") from None
            if not chunk:
                raise WSError("closed")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _send(self, opcode: int, payload: bytes) -> None:
        mask = os.urandom(4)
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack("!Q", n)
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        try:
            self.sock.sendall(head + mask + body)
        except OSError:
            raise WSError("lost") from None

    def send_text(self, text: str) -> None:
        self._send(0x1, text.encode())

    def recv(self, timeout: float) -> Optional[str]:
        """one text message, or None when nothing arrived within timeout."""
        if not self._buf and not (isinstance(self.sock, ssl.SSLSocket) and self.sock.pending()):
            try:
                ready, _, _ = select.select([self.sock], [], [], timeout)
            except (OSError, ValueError):
                raise WSError("lost") from None
            if not ready:
                return None
        while True:
            b0, b1 = self._read(2)
            fin, op, n = b0 & 0x80, b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._read(8))[0]
            mask = self._read(4) if b1 & 0x80 else None
            if n > FRAME_MAX or sum(map(len, self._parts)) + n > FRAME_MAX:
                raise WSError("too_large")
            data = self._read(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if op == 0x9:
                self._send(0xA, data)
                continue
            if op == 0xA:
                continue
            if op == 0x8:
                raise WSError("closed")
            if op in (0x1, 0x2, 0x0):
                self._parts.append(data)
                if fin:
                    msg, self._parts = b"".join(self._parts), []
                    return msg.decode("utf-8", "replace")
                continue
            raise WSError("bad_frame")

    def close(self) -> None:
        try:
            self._send(0x8, struct.pack("!H", 1000))
        except WSError:                      # the other side is gone already
            pass
        try:
            self.sock.close()
        except OSError:
            pass


class Feed:
    """One upstream socket's lines. `opener()` -> a connected client (send_text, recv, close); `opening` is the one message,
    `first` what its answer must hold before a line is kept (None: every message is a line)."""

    def __init__(self, key: tuple, opener: Callable[[], Any], opening: str, still_ok: Callable[[], bool],
                 first: Optional[list] = None):
        self.key, self.opener, self.opening, self.still_ok, self.first = key, opener, opening, still_ok, first
        self.lines: deque = deque()
        self.mark = 0                      # the replay mark of the newest line
        self.readers = 0
        self.last_reader = time.monotonic()
        self.dropped = False
        self.sockets_opened = 0            # observability for tests


class Feeds:
    """Every open feed of this process, by (connection, owner, the call's declaration, canonical arguments)."""

    def __init__(self, fault: Callable[[str], Any] = lambda kind: None):
        self.cond = threading.Condition()
        self.feeds: dict[tuple, Feed] = {}
        self.fault = fault

    def join(self, key: tuple, opener, opening: str, still_ok, first: Optional[list] = None) -> Feed:
        """The feed for key, opened if it is not; the caller is one more reader until `leave`."""
        with self.cond:
            f = self.feeds.get(key)
            if f is None or f.dropped:
                if len(self.feeds) >= FEEDS_MAX:
                    raise Full()
                f = self.feeds[key] = Feed(key, opener, opening, still_ok, first)
                threading.Thread(target=self._run, args=(f,), daemon=True, name="feed").start()
            f.readers += 1
            f.last_reader = time.monotonic()
            return f

    def leave(self, f: Feed) -> None:
        with self.cond:
            f.readers = max(0, f.readers - 1)
            f.last_reader = time.monotonic()

    def after(self, f: Feed, mark: int, wait_s: float) -> Optional[list]:
        """lines past `mark` as [(mark, text)], waiting up to wait_s; None when the feed was dropped."""
        end = time.monotonic() + wait_s
        with self.cond:
            while True:
                if f.dropped:
                    return None
                if f.mark > mark:
                    first = f.mark - len(f.lines) + 1
                    return [(first + i, t) for i, t in enumerate(f.lines) if first + i > mark]
                left = end - time.monotonic()
                if left <= 0:
                    return []
                self.cond.wait(left)

    def _drop(self, f: Feed) -> None:
        with self.cond:
            f.dropped = True
            if self.feeds.get(f.key) is f:
                del self.feeds[f.key]
            self.cond.notify_all()

    def _wanted(self, f: Feed) -> bool:
        with self.cond:
            return not f.dropped and (f.readers > 0 or time.monotonic() - f.last_reader <= LINGER_SECONDS)

    def _run(self, f: Feed) -> None:
        """However it ends, the feed is dropped: one that ran no more and stood on would keep its readers waiting for ever."""
        try:
            self._follow(f)
        except Exception:  # noqa: BLE001 — a store that is away for a moment: the readers come back, and open it anew
            self.fault("feed_broke_off")
        finally:
            self._drop(f)

    def _follow(self, f: Feed) -> None:
        backoff = 1.0
        while self._wanted(f):
            if not f.still_ok():
                break
            try:
                c = f.opener()
                f.sockets_opened += 1
            except WSError:
                c = None
            except Exception:  # noqa: BLE001 — a key that cannot be read, a refused Grant: the feed ends
                self.fault("feed_open_refused")
                break
            if c is not None:
                try:
                    if self._serve(f, c):
                        backoff = 1.0
                except WSError:              # said below, as a socket that is down
                    pass
                finally:
                    c.close()
                if not self._wanted(f) or f.dropped:
                    break
            self.fault("feed_socket_down")
            deadline = time.monotonic() + backoff
            while time.monotonic() < deadline and self._wanted(f):
                time.sleep(TICK)
            backoff = min(BACKOFF_MAX, backoff * 2)

    def _serve(self, f: Feed, c) -> bool:
        """run one connection; True if it carried a line. Returns when nothing wants the feed or its Grant stops checking."""
        c.send_text(f.opening)
        got, answered = False, f.first is None
        answer_by = time.monotonic() + ANSWER_SECONDS
        recheck = time.monotonic() + RECHECK_SECONDS
        while self._wanted(f):
            if time.monotonic() >= recheck:
                recheck = time.monotonic() + RECHECK_SECONDS
                if not f.still_ok():
                    self._drop(f)
                    return got
            msg = c.recv(TICK)
            if not answered:
                if time.monotonic() >= answer_by:
                    raise WSError("no_answer")
                answered = msg is not None and answers(msg, f.first)
                if not answered:
                    continue
            if msg is None:
                continue
            got = True
            with self.cond:
                f.mark += 1
                f.lines.append(msg)
                while len(f.lines) > LINES_MAX:
                    f.lines.popleft()
                self.cond.notify_all()
        return got
