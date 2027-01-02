"""What comes from a service piece by piece: words as they are spoken, a recording.

Many follow the same live thing, and the Broker gives it once: live.py has that one stream. Here stands who may have it, asked again and again while it
runs, and in which form they get it.
"""

import collections
import contextlib
import itertools
import json
import re
import threading
import time
import uuid

from core.api.changes.wait import wait_for
from core.api.connections.behind_node import list_in, may_have, no_words
from core.api.connections.broker import LOST, ask_broker, new_number, opened, silent, who_asks
from core.api.connections.described import connection_of
from core.api.connections.grant import active_for
from core.api.connections.live import join, words_of
from core.api.nodes.settings import value_of
from core.api.request import time_limit
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

BROKE_OFF = 5                       # a stream that was over so soon is not begun again here: the browser comes back later
QUIET = 15                          # seconds without a line, and None is given: the web in between ends an answer that is silent for a minute
PIECE = 1 << 16                     # of a file, as it goes on to the browser
LONGEST_FILE = 512 << 20            # as in shared/contracts/broker/broker.schema.json#max_bytes/maximum
FILE_SECONDS = 600                  # one answer with a file. A player asks for the rest from the byte it has
BEGIN_FILE = 30                     # seconds until a service begins to send one
GIVEN_AT_ONCE = 200                 # lines of one answer of read_new: what a model can still read at once. `total` says that there are more
MEDIA = re.compile(r"(audio|video)/[a-z0-9][a-z0-9.+-]{0,63}")
LIMITS = {"stream": "streams_at_once", "file": "files_at_once", "follow": "follow_at_once"}

LOCK = threading.Lock()             # of OPEN
OPEN: collections.Counter = collections.Counter()       # (person, "stream" | "file" | "follow") -> how many


# ---- to a browser

def stream_from(caller, connection, ask):
    """* Lines as they come, or a file. ask: {name, inputs, node, start}; `node`: it is read through its owner, and who may, a
    recording too, is asked there (behind_node.py).
    Among the lines None stands for: it goes on, and nothing came.

    Everything is asked before the first piece. After it lines only end; a file ends only when it is whole, and else breaks off with a Refusal."""
    name, start = ask["name"], ask.get("start")
    if start is not None and (type(start) is not int or not 0 <= start < 10**12): raise Refusal(400, "invalid", "start is a whole number.")
    person, found, grant, inputs = _what(caller, connection, ask)
    call = found.body.get("calls", {}).get(name) or {}
    asked = who_asks(found, name, inputs, person, grant)
    if call.get("answer") != "bytes":
        if not _gets_live(caller): raise no_words()
        if not call.get("stream"): raise Refusal(400, "invalid", "This does not come piece by piece. Ask it.")

    def still():
        """The same person, the same inputs, the same Grant. Anything else is another stream."""
        try: return _what(caller, connection, ask) == (person, found, grant, inputs)
        except Refusal: return False
    return _begun(_file(caller, asked, start, still) if call.get("answer") == "bytes" else _lines(caller, asked, start or 0, still))


def _gets_live(caller):
    with as_caller(caller) as base: return base.execute("SELECT core_gets_live()")[0][0]


def _what(caller, connection, ask):
    """-> whose key, by which Connection and Grant, with which inputs"""
    name, inputs = ask["name"], ask.get("inputs") or {}
    if not ask.get("node"):
        found = connection_of(caller, connection)
        return caller.account, found, active_for(caller, caller.account, found.name).id, inputs
    behind = may_have(caller, ask["node"], name)
    if behind.connection.id != connection: raise no_words()
    file = behind.declared.files.get(name)
    if not file: return behind.owner, behind.connection, behind.grant, behind.inputs
    which = inputs.get("file")
    if not isinstance(which, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", which): raise Refusal(400, "invalid", "Which file: it is not said.")
    # The Broker checks that this file belongs to what the other inputs name.
    return behind.owner, behind.connection, behind.grant, {**behind.inputs, file["value"]: int(which) if which.isdigit() and len(which) <= 15 else which}


def _begun(pieces):
    """Goes to its first `yield`, so that a refusal comes before the answer begins, and so that whoever goes away frees the place."""
    next(pieces)
    return pieces


def _lines(caller, asked, place, still):
    reader = object()
    with _place(caller, "stream"):
        live = join(asked, reader, place)
        try:
            live.begun()
            yield
            yield None                                      # the answer begins now, and not with the first word somebody says
            began = right = time.monotonic()
            longest, every = value_of("stream_longest_seconds"), value_of("right_asked_every_seconds")
            while time.monotonic() - began < longest:
                lines = live.lines_after(place, reader, min(every, QUIET))
                for place, line in lines or (): yield {"mark": place, "line": line}
                if lines is None: return                    # it is over, or this one was too far behind; a new reading goes on from its mark
                if lines: live.has(reader, place)
                else:
                    if live.counts_anew(place): place = 0   # their mark is of a stream that is gone. Rather a line twice than one never
                    yield None
                if time.monotonic() - right < every: continue
                time_limit.begin()
                if not still(): return
                right = time.monotonic()
        finally: live.leave(reader)


def words_from(caller, node, name, pick):
    """* The lines behind a Node as they come, for a browser. Each piece is {lines, gone}: those that are new or were said anew, whole and in their order, and
    the ids of those the service took back. pick: where in the answer the list is.

    The live stream only wakes, as in read_new: it is that of a whole room, and this Node is one meeting there. So what it says goes to nobody, and each time
    the words of this meeting alone are read."""
    behind = _goes_on(caller, node, name)

    def still():
        try: return may_have(caller, node, name) == behind
        except Refusal: return False
    return _begun(_words(caller, behind, name, pick, still))


def _goes_on(caller, node, name):
    behind = may_have(caller, node, name)
    if not behind.wake: raise Refusal(409, "refused", "Nothing says when there is more of this. Ask it again later.")
    return behind


def _words(caller, behind, name, pick, still):
    reader, woken, had, live = object(), threading.Event(), {}, None
    longest, every, right_every = (value_of(name) for name in ("stream_longest_seconds", "words_read_every_seconds", "right_asked_every_seconds"))
    with _place(caller, "stream"):
        try:
            yield None
            began = right = said = joined = time.monotonic()
            while time.monotonic() - began < longest:
                if live is None or live.over:               # over: nobody spoke for a while, or it broke off
                    if live and (live.no or time.monotonic() - joined < BROKE_OFF): return
                    live, joined = _woken_by(behind, reader, woken.set), time.monotonic()
                try: answer = _newest(live, behind, name, every); piece = answer and _changed(list_in(answer, pick), had, behind.wake["line"])
                except Refusal: return                      # the browser asks for the whole, and is told why
                if piece: yield {"mark": len(had), "line": json.dumps(piece)}
                elif time.monotonic() - said >= QUIET: yield None
                if piece or time.monotonic() - said >= QUIET: said = time.monotonic()
                woken.wait(every)
                woken.clear()
                if time.monotonic() - right < right_every: continue
                time_limit.begin()
                if not still(): return
                right = time.monotonic()
        finally:
            if live: live.leave(reader)


def _changed(lines, had, name):
    """What is other than what this reader has. None: nothing is. had: {id: its line}, and is then what they have."""
    now = {str(line[name]): line for line in lines if isinstance(line, dict) and line.get(name) is not None}
    new, gone = [line for id, line in now.items() if had.get(id) != line], [id for id in had if id not in now]
    had.clear()
    had.update(now)
    return {"lines": new, "gone": gone} if new or gone else None


def _woken_by(behind, reader, wake):
    live = join(who_asks(behind.connection, behind.wake["by"], behind.wake["inputs"], behind.owner, behind.grant), reader, None)
    live.wakes[reader] = wake
    return live


def _newest(live, behind, name, every):
    """The answer read last for all who follow this one, or None while it is read for the first time. It never waits for the service."""
    return _words_of(behind, name).newest(live, every, lambda: _read(behind, name))


def read_once(behind, name):
    """The answer now. Of what goes on it is shared with all who ask or follow, so it may be some seconds old."""
    if not behind.wake: return _read(behind, name)
    return _words_of(behind, name).at_once(value_of("words_read_every_seconds"), lambda: _read(behind, name))


def _words_of(behind, name): return words_of(behind.owner, behind.grant, behind.connection.id, name, behind.inputs)


def _read(behind, name): return ask_broker(behind.connection, name, behind.inputs, str(uuid.UUID(new_number())), behind.owner, behind.grant)


def _file(caller, asked, start, still):
    with _place(caller, "file"):
        if start: asked["range"] = "bytes=%d-" % start
        with opened("/bytes", {"v": 1, "bytes_id": str(uuid.UUID(new_number())), **asked}, BEGIN_FILE) as answer:
            yield
            kind = (answer.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            length = answer.headers.get("Content-Length") or ""
            # What a service calls a page is never shown as one at our own address.
            yield {"status": answer.status, "type": kind if MEDIA.fullmatch(kind) else "application/octet-stream",
                   "length": int(length) if length.isdigit() else None, "range": answer.headers.get("Content-Range")}
            began = right = time.monotonic()
            sent, every = 0, value_of("right_asked_every_seconds")
            while piece := _piece(answer):
                sent += len(piece)
                if sent > LONGEST_FILE or time.monotonic() - began > FILE_SECONDS: raise silent("This file is longer than is given at once.")
                if time.monotonic() - right >= every:
                    time_limit.begin()
                    if not still(): raise no_words()
                    right = time.monotonic()
                yield piece


def _piece(answer) -> bytes:
    """None left. One that broke off is refused: the service may have said no length, and then half of it would pass for the whole."""
    try: return answer.read(PIECE)
    except LOST as lost: raise silent("It broke off.") from lost


# ---- to who asks once and waits

def read_new(caller, node, name, inputs, after=0, wait=0):
    """* The words behind a Node that are new after this place, as soon as there are any. node, name, inputs: as for ask_about, but only `pick`.

    The live stream only wakes: it may carry more than stands behind this Node, and is not cut to what others may have. What is given is read by the same call as in
    ask_about. after: how many finished lines are known, as a number or in digits: the `next` of the answer before. A line still being spoken is not given yet, nor
    is any after it.
    wait: seconds. 0: it is read once, now, on the thread of whoever asks, as by ask_about. Then nothing is followed and no place taken, and the answer is no Waits.
    look runs on the few threads that answer everybody who waits, so it asks the database and never the Broker: that is done by threads of live.py."""
    if isinstance(after, str) and after.isascii() and after.isdigit(): after = int(after)
    if not isinstance(inputs, dict) or set(inputs) != {"pick"} or type(after) is not int or after < 0:
        raise Refusal(400, "invalid", "It takes pick, and after, a whole number from 0.")
    if type(wait) is not int or not 0 <= wait <= time_limit.WAIT_SECONDS: raise Refusal(400, "invalid", "wait is 0 to %d seconds" % time_limit.WAIT_SECONDS)
    behind = _goes_on(caller, node, name)

    reader, live, right, leaving = object(), None, time.monotonic(), []
    words_every, right_every = value_of("words_read_every_seconds"), value_of("right_asked_every_seconds")
    nothing = {"items": [], "after": after, "next": after, "total": after}

    def new_of(answer):
        if answer is None: return None                      # it is still being read
        lines = _finished(list_in(answer, inputs["pick"]), behind.wake)
        nothing["total"] = len(lines)
        if len(lines) <= after: return None
        still()                                             # once more, right before they are handed over
        new = [{**line, "id": line[behind.wake["line"]]} for line in lines[after:after + GIVEN_AT_ONCE]]
        return {"items": new, "after": after, "next": after + len(new), "total": len(lines)}

    def look():
        nonlocal live, right
        if live is None:                                    # taken here and not before: whoever is never looked for holds nothing
            leaving.append(_take_place(caller, "follow"))
            live = _woken_by(behind, reader, waits.wake)
            leaving.append(lambda: live.leave(reader))
        live.refuse_if_not_begun()
        if time.monotonic() - right >= right_every: right = still()
        return new_of(_newest(live, behind, name, words_every))

    def still():
        if may_have(caller, node, name) != behind: raise no_words()
        return time.monotonic()

    def leave():
        while leaving: leaving.pop()()

    if wait == 0: return new_of(read_once(behind, name)) or nothing
    waits = wait_for(look, wait, every=words_every).otherwise(nothing).at_end(leave)
    return waits


def _finished(lines, wake):
    """The lines up to the first that is not finished, each once. So a place is a number that never moves: nothing before it is still changed."""
    lines = [line for line in lines if isinstance(line, dict) and line.get(wake["line"]) is not None]
    once = {str(line[wake["line"]]): line for line in lines}
    return list(itertools.takewhile(lambda line: bool(line.get(wake["finished"])), once.values()))


# ---- how many at once

@contextlib.contextmanager
def _place(caller, kind):
    free = _take_place(caller, kind)
    try: yield
    finally: free()


def _take_place(caller, kind):
    """One more open for this person in this process. -> what gives the place back."""
    who, most = (caller.person, kind), value_of(LIMITS[kind])
    with LOCK:
        if OPEN[who] >= most: raise Refusal(429, "limit", "As many are open as may be at once. Close one first.", what=LIMITS[kind])
        OPEN[who] += 1

    def free():
        with LOCK:
            OPEN[who] -= 1
            if not OPEN[who]: del OPEN[who]
    return free
