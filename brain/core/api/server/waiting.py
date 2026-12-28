"""Readers that wait for a change hold no thread: one thread keeps them all, and a few read for whoever was woken.

A reader of GET /v1/stream looks once on its own thread. When there is nothing for it yet and it asked to wait, its socket is kept
here and the thread returns. The change listener names the changed nodes; whoever waits on one of them is read for, as that caller, by one of
READERS threads, and answered when something came. A wait that ends is read for once more and answered.

BRAIN_STREAM_READERS sets how many threads read (8). 0: each reader keeps its own thread for as long as it waits.
"""

import heapq
import os
import socket
import threading
import time
from collections import deque

from core.api.stream import changes
from core.api.stream import listener
from core.api.request import context
from core.api.request import errors

from core.api.request import time_bound

READERS = max(0, int(os.environ.get("BRAIN_STREAM_READERS", "8")))
SEND_S = 20.0        # a client that does not take its answer holds a reading thread no longer than this
LOOK_S = 0.5         # how often a stopping process is noticed


class Kept:
    """one reader that waits: its request, where it is in the stream, and what its thread knew of the caller"""
    def __init__(s, h, reading, waiter):
        s.h, s.reading, s.waiter, s.state, s.more = h, reading, waiter, context.thread_state(), context.timing_state()
        s.reading_now, s.again, s.due, s.done = False, False, None, False


class Waiting:
    def __init__(s, readers):
        s.cv, s.timers, s.jobs, s.jcv = threading.Condition(), [], deque(), threading.Condition()
        s.kept, s.order = set(), 0
        threading.Thread(target=s.run, daemon=True, name="waiting-readers").start()
        for i in range(readers): threading.Thread(target=s.read, daemon=True, name="reader-%d" % i).start()

    def keep(s, k):
        """takes the request over from its thread, whose last act this is (server/handler.py, finish)"""
        k.h.connection.settimeout(SEND_S)
        with s.cv: s.kept.add(k); s.at(k, k.reading.end)
        k.waiter.tell(lambda: s.woken(k))

    def at(s, k, when):
        """under cv: look for k at `when`, or sooner when that is already planned"""
        if k.due is not None and k.due <= when: return
        k.due = when; s.order += 1; heapq.heappush(s.timers, (when, s.order, k)); s.cv.notify()

    def woken(s, k):
        """called on the listener's thread too: it only notes the time of the next look, at most one per REREAD_S"""
        with s.cv:
            if k.reading_now: k.again = True
            elif not k.done: s.at(k, min(k.reading.read_at + changes.REREAD_S, k.reading.end))

    @staticmethod
    def hand(k, ready):
        """under cv: k is read for now, by one thread; the plan may name it more than once"""
        if k.reading_now or k.done: return
        k.due, k.reading_now, k.again = None, True, False; ready.append(k)

    def run(s):
        while True:
            with s.cv:
                now = time.monotonic()
                left = s.timers[0][0] - now if s.timers else LOOK_S
                if left > 0: s.cv.wait(min(left, LOOK_S)); now = time.monotonic()
                ready = []
                while s.timers and s.timers[0][0] <= now:
                    when, _, k = heapq.heappop(s.timers)
                    if k.due == when: s.hand(k, ready)
                if time_bound.LEAVING[0]:
                    for k in s.kept: s.hand(k, ready)
            if ready:
                with s.jcv: s.jobs.extend(ready); s.jcv.notify(len(ready))

    def read(s):
        while True:
            with s.jcv:
                while not s.jobs: s.jcv.wait()
                k = s.jobs.popleft()
            try: s.look(k)
            except Exception as e: errors.log_fault("a look", e)
            finally:
                context.take_thread_state(None); context.take_timing_state(None)

    def look(s, k):
        """one look for one reader, as its caller: an answer, or it waits on"""
        context.take_thread_state(k.state); context.take_timing_state(k.more); time_bound.long_lived()
        last = k.reading.over()           # before the look, so a change that came by then is in it
        try:
            ev = k.reading.look()
            answer = (200, k.reading.answer(ev)) if ev or last else None
        except errors.Fail as f: answer = f.status, dict({"error": f.msg}, **f.extra)
        except Exception as e: errors.log_fault("a look", e); answer = 500, {"error": "server error"}
        if answer is None:
            with s.cv:
                k.reading_now = False
                # a page of positions it may not see: read on at once; else at most one look per REREAD_S, or at the end of its wait
                s.at(k, time.monotonic() if k.reading.full else min(k.reading.read_at + changes.REREAD_S, k.reading.end) if k.again else k.reading.end)
            return
        with s.cv: k.done = True; s.kept.discard(k)
        listener.L.unregister(k.waiter)
        k.h.answer_later(*answer)


_ONE: list = []
_LOCK = threading.Lock()


def take(k):
    with _LOCK:
        if not _ONE: _ONE.append(Waiting(READERS))
    _ONE[0].keep(k)


def stream(h, me, q):
    """GET /v1/stream for the request h"""
    sock = getattr(h, "connection", None)
    if not READERS or not isinstance(sock, socket.socket): return h.send(200, changes.stream(me, q))
    r = changes.Reading(me, q)
    if not r.wait: return h.send(200, r.answer(r.look()))
    time_bound.long_lived()
    w, kept = r.listen(), False           # before the first look, so nothing falls between the two
    try:
        ev = r.look()
        if ev or r.over(): return h.send(200, r.answer(ev))
        context.keep(sock); kept = True
        h.later = Kept(h, r, w)
        return None
    finally:
        if not kept: listener.L.unregister(w)
