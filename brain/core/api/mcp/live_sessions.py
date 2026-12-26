"""The held MCP streams: one hub thread serves them all, and one tool list is kept per kind of caller."""

import json
import os
import socket
import threading
import time
import traceback

from core.api.request import context
from core.api.request import errors
from core.api.request import held
from core.api.tools import offer
from core.api.tools import session as tools_session
from core.api.tools import tool_list

# ---- listChanged: GET /mcp opens an SSE stream that says notifications/tools/list_changed when the caller's tool list changes ------
# ONE shared list per process per caller key (caller, chosen collections, a task token's bound: everything tx() and declared() read),
# rebuilt only when the change listener's tool version moves (records/listener.py reads core_tools_moved per changed window), then
# fanned out only when the list really changed. At idle no database work.
# A stream holds NO thread, since one waking thread per held stream would starve the API at a thousand streams. After the handshake the
# socket is handed to this process's one stream hub (one thread, a timer heap): the connection's thread returns at once, and an idle
# stream is a socket and a few fields.
# The hub wakes only for (1) the listener's tool version moving (one callback, then one rebuild per caller key, in a small worker pool,
# never per stream), (2) its timer heap: a keep-alive comment per stream every SSE_PING_S (staggered), a stream's
# end at MCP_SSE_MAX_S, a key's clocks the database writes nothing for (a gone tool's `until`; SSE_REFRESH_S for a link's until),
# (3) posted work (a stream joining, a build done, a write to a node open in a session), and (4) one process-wide check every
# MCP_SSE_POLL_S (the listener up or down; while it is down each caller key rebuilds every MCP_SSE_POLL_S, never each stream).
SSE_MAX_S = float(os.environ.get("MCP_SSE_MAX_S", "600"))
SSE_POLL_S = float(os.environ.get("MCP_SSE_POLL_S", "2"))          # the hub's one process-wide check; key polls only while the listener is down
SSE_PING_S = 50.0                                                        # keep-alive comment per stream, under an edge's 60 s idle limit
SSE_GAP_S = 2.0         # at most one rebuild per key per gap (a burst of changes: one rebuild)
SSE_EVENT = b"event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}).encode() + b"\n\n"


class _Key:
    """one caller key's shared list in the hub: h as last built, seen = the listener's tools_ver it was built at"""
    __slots__ = ("key", "me", "coll", "h", "seen", "built", "exp", "busy", "streams", "due")
    def __init__(k, key, me, coll):
        k.key, k.me, k.coll = key, me, coll
        k.h = k.seen = None; k.built, k.exp, k.busy, k.streams, k.due = 0.0, 0.0, False, set(), None


class _Stream:
    """one held stream: a socket (or, offline, a writer), its key, the list hash it last told its client about. A stream
    started with a session (its session header) also knows that session, the node open in it, and the hash of the tools
    that fit it: its client is told when that hash moves, not when the caller's whole list does (_SESSION_STREAMS)"""
    __slots__ = ("sock", "w", "key", "h", "end", "out", "gone", "session", "open_node", "fitting", "__weakref__")
    def __init__(st, sock, w, key, h, session=None, open_node=None, fitting=None):
        st.sock, st.w, st.key, st.h = sock, w, key, h
        st.end, st.out, st.gone = time.monotonic() + SSE_MAX_S, b"", False
        st.session, st.open_node, st.fitting = session, open_node, fitting


_ENTRIES: dict = {}                 # caller key -> _Key, while it has streams (the hub's thread owns them; _HLK guards the map)
_HLK = threading.Lock()
_OPENING: dict = {}                 # caller key -> [event, (hash, build)]: one starting build shared by a key's concurrent openers


class _Hub:
    """one thread per process: a timer heap (pings, ends, key clocks) and a queue of posted work, waiting on one condition; a pool of
    two builder threads. Only stdlib modules the code check allows (threading, socket, collections): no selector, so a closed client is
    seen when its next keep-alive comment is written (a peek first, then the send), at most SSE_PING_S later"""
    def __init__(h):
        import collections
        h.cv = threading.Condition()
        h.posted, h.timers, h.seq = collections.deque(), [], 0
        h.jobs, h.jcv = collections.deque(), threading.Condition()
        h.subbed = False
        threading.Thread(target=h.run, daemon=True, name="sse-hub").start()
        for i in range(2): threading.Thread(target=h.worker, daemon=True, name="sse-build-%d" % i).start()

    def post(h, fn):
        with h.cv: h.posted.append(fn); h.cv.notify()

    def at(h, t, fn):                                        # a binary heap of (t, seq, fn), kept by hand (heapq is not on the allow-list)
        h.seq += 1; q = h.timers; q.append((t, h.seq, fn)); i = len(q) - 1
        while i and q[(i - 1) // 2][:2] > q[i][:2]: q[i], q[(i - 1) // 2] = q[(i - 1) // 2], q[i]; i = (i - 1) // 2

    def pop(h):
        q = h.timers; top = q[0]; last = q.pop()
        if q:
            q[0] = last; i, n = 0, len(q)
            while True:
                c = 2 * i + 1
                if c >= n: break
                if c + 1 < n and q[c + 1][:2] < q[c][:2]: c += 1
                if q[i][:2] <= q[c][:2]: break
                q[i], q[c] = q[c], q[i]; i = c
        return top

    def run(h):
        h.at(time.monotonic() + SSE_POLL_S, h.tick)
        while True:
            with h.cv:
                if not h.posted:
                    wait = (h.timers[0][0] - time.monotonic()) if h.timers else None
                    if wait is None or wait > 0: h.cv.wait(wait)
                fns = list(h.posted); h.posted.clear()
            for fn in fns:
                try: fn()
                except Exception: traceback.print_exc()
            now = time.monotonic()
            while h.timers and h.timers[0][0] <= now:
                fn = h.pop()[2]
                try: fn()
                except Exception: traceback.print_exc()

    def worker(h):
        while True:
            with h.jcv:
                while not h.jobs: h.jcv.wait()
                job = h.jobs.popleft()
            try: job()
            except Exception: traceback.print_exc()

    # ---- streams
    def add(h, st, me, coll):
        with _HLK:
            k = _ENTRIES.get(st.key)
            if k is None: k = _ENTRIES[st.key] = _Key(st.key, me, coll)
            if st.session is not None:
                _SESSION_STREAMS.setdefault(st.session, set()).add(st)
        k.streams.add(st); tool_list.SSE_COUNTS["streams"] += 1
        if k.h is not None and k.h != st.h and k.seen is not None: h.send(st, SSE_EVENT); st.h = k.h   # moved while it opened
        h.at(time.monotonic() + SSE_PING_S * (0.5 + 0.5 * ((id(st) >> 4) % 997) / 997.0), lambda: h.ping(st))   # staggered
        h.at(st.end, lambda: h.drop(st))
        h.plan(k)

    def ping(h, st):
        if st.gone: return
        if st.sock is not None:                              # a client that closed: its socket reads end-of-file
            try:
                if st.sock.recv(1, socket.MSG_PEEK) == b"": h.drop(st); return
            except (BlockingIOError, InterruptedError): pass
            except OSError: h.drop(st); return
        tool_list.SSE_COUNTS["pings"] += 1; h.send(st, b": ping\n\n")
        if not st.gone: h.at(time.monotonic() + SSE_PING_S, lambda: h.ping(st))

    def send(h, st, b):
        if st.gone: return
        if st.sock is None:                                  # offline writer (the test's handler): written at once
            try: st.w.write(b); st.w.flush()
            except (BrokenPipeError, ConnectionResetError, OSError): h.drop(st)
            return
        st.out += b; h.flush(st)

    def flush(h, st):
        if st.gone: return
        try:
            while st.out:
                n = st.sock.send(st.out)
                st.out = st.out[n:]
        except (BlockingIOError, InterruptedError): pass
        except OSError: h.drop(st); return
        if len(st.out) > 65536: h.drop(st)                   # a client that stopped reading is let go
        elif st.out: h.at(time.monotonic() + 0.2, lambda: h.flush(st))   # the socket's buffer was full: try again shortly

    def drop(h, st):
        if st.gone: return
        st.gone = True; tool_list.SSE_COUNTS["streams"] -= 1
        if st.sock is not None:
            try: st.sock.close()
            except OSError: pass
        with _HLK:
            k = _ENTRIES.get(st.key)
            if k is not None:
                k.streams.discard(st)
                if not k.streams: del _ENTRIES[st.key]
            if st.session is not None:
                same_session = _SESSION_STREAMS.get(st.session)
                if same_session is not None:
                    same_session.discard(st)
                    if not same_session:
                        del _SESSION_STREAMS[st.session]

    # ---- sessions: a stream started in a session is told when the tools that fit its open node change
    def session_changed(self, session):
        """the session has another node open (a call in this process): its streams look again"""
        with _HLK:
            streams = list(_SESSION_STREAMS.get(session, ()))
        for stream in streams:
            self.look_again(stream)

    def on_nodes(self, nodes):
        self.post(lambda: self.nodes_written(nodes))      # from the listener's thread: never blocks it

    def nodes_written(self, nodes):
        """nodes were written (None: any): every session stream whose open node is one of them looks again (its kind, a
        field a `when` reads, a fact, or the caller's right to change it may have changed)"""
        with _HLK:
            streams = [stream for group in _SESSION_STREAMS.values() for stream in group]
        for stream in streams:
            if stream.open_node is None:
                continue
            if nodes is None or stream.open_node in nodes:
                self.look_again(stream)

    def look_again(self, stream):
        """work out, on a builder thread, which tools fit the stream's session now; tell its client when that changed"""
        if stream.gone:
            return
        entry = _ENTRIES.get(stream.key)
        if entry is None:
            return

        def job():
            context.AGENT.bound = entry.key[2]
            try:
                fitting, open_node = fitting_now(entry.me, entry.coll, stream.session)
            except errors.Fail:
                return                               # a refusal (a session gone, 404): nothing to tell this stream
            self.post(lambda: self.told(stream, fitting, open_node))

        with self.jcv:
            self.jobs.append(job)
            self.jcv.notify()

    def told(self, stream, fitting, open_node):
        stream.open_node = open_node
        if fitting != stream.fitting:
            stream.fitting = fitting
            self.send(stream, SSE_EVENT)

    # ---- keys: one rebuild per key, when its list may have moved
    def on_tools(h):
        h.post(h.check)                                      # from the listener's thread: never blocks it

    def check(h):
        now = time.monotonic()
        for k in list(_ENTRIES.values()):
            if not k.streams and not k.busy and now - k.built > SSE_MAX_S:   # an opener that never joined: its key is let go
                with _HLK:
                    if _ENTRIES.get(k.key) is k and not k.streams: del _ENTRIES[k.key]
                continue
            h.plan(k)

    def tick(h):                                             # the one process-wide timer: catches the listener going down or a missed callback
        h.check(); h.at(time.monotonic() + SSE_POLL_S, h.tick)

    def due(h, k, L, now):
        if k.h is None: return now
        if L.up and k.seen != L.tools_ver: return max(now, k.built + SSE_GAP_S)
        return k.exp if L.up else min(k.exp, k.built + SSE_POLL_S)

    def plan(h, k):
        if k.busy or not k.streams: return
        L = tool_list._listener(); now = time.monotonic(); t = h.due(k, L, now)
        if t <= now: return h.start(k)
        if k.due is None or t < k.due - 1e-6 or k.due <= now:
            k.due = t; h.at(t, lambda: h.fire(k))

    def fire(h, k):
        k.due = None
        if _ENTRIES.get(k.key) is k: h.plan(k)

    def start(h, k):
        k.busy = True
        def job():
            context.AGENT.bound = k.key[2]                          # what tx() passes to the core for this key (a task token's bound)
            try: r = tool_list._build(None, k.me, k.coll)
            except Exception: r = None; traceback.print_exc()
            h.post(lambda: h.built(k, r))
        with h.jcv: h.jobs.append(job); h.jcv.notify()

    def built(h, k, r):
        k.busy = False
        if r is None: k.built = time.monotonic(); k.exp = k.built + SSE_POLL_S; return h.plan(k)
        lst, seen, at, exp = r
        h.take(k, tool_list._hash(lst), seen, at, exp)
        h.plan(k)

    def take(h, k, nh, seen, at, exp):
        if k.built and at < k.built: return                  # an older build than the one it has
        k.seen, k.built, k.exp = seen, at, exp
        if nh != k.h:
            if k.h is not None: tool_list.SSE_COUNTS["changed"] += 1
            k.h = nh
            for st in list(k.streams):                       # the fan-out: only streams whose client saw another list
                if st.session is not None:               # a session stream: told only if what fits it changed
                    st.h = nh
                    h.look_again(st)
                elif st.h != nh: st.h = nh; h.send(st, SSE_EVENT)


_HUB: list = []
_HUBLK = threading.Lock()
_SESSION_STREAMS: dict = {}         # session id -> its held streams (owned like _ENTRIES; _HLK guards it)


def fitting_now(me, coll, session):
    """(hash of the tools that fit the session's open node now, the open node's id): what a session stream compares"""
    fitting = offer.only_fitting(me, tool_list.tools_list_kept(me, coll), session)
    return tool_list._hash(fitting), tools_session.open_node_id(me, session)


def session_changed(session):
    """a call in this process put another node open in this session: the session's streams here are told if what fits
    changed. A stream held by another process learns it when its caller's list is next rebuilt (at most
    SSE_REFRESH_S)."""
    if session is None:
        return
    for one in _HUB:                                         # none yet: no stream to tell
        one.post(lambda one=one: one.session_changed(session))


def _hub():
    with _HUBLK:
        if not _HUB: _HUB.append(_Hub())
        hb = _HUB[0]
        if not hb.subbed:
            L = tool_list._listener(); L.subscribe_tools(hb.on_tools)
            if hasattr(L, "subscribe_nodes"):
                L.subscribe_nodes(hb.on_nodes)               # a write to a node open in a session (session streams)
            hb.subbed = True
    return hb


def sse(h, me, coll=None, session=None):
    """open one stream: a fresh starting list (built no longer than SSE_POLL_S ago at the listener's current counter:
    a stale start could hide a later change from it for good), the headers and ": open", then the socket goes to the hub and
    this thread returns"""
    hb = _hub(); key = tool_list._key(me, coll); L = tool_list._listener(); now = time.monotonic(); mine = None
    with _HLK:
        k = _ENTRIES.get(key); fl = _OPENING.get(key)
        if k is not None and k.h is not None and not k.busy and now - k.built <= SSE_POLL_S and (not L.up or k.seen == L.tools_ver):
            base, fresh = k.h, None
        elif fl is None:
            mine = fl = _OPENING[key] = [threading.Event(), None]   # this opener builds; the key's other openers wait for it
    if mine is not None:
        try:
            lst, seen, at, exp = tool_list._build(None, me, coll); fl[1] = (tool_list._hash(lst), (seen, at, exp))
        finally:
            with _HLK:
                _OPENING.pop(key, None)
                if fl[1] is not None and key not in _ENTRIES:   # a new key starts from this build at once, so openers after it reuse it
                    kk = _ENTRIES[key] = _Key(key, me, coll); kk.h = fl[1][0]; kk.seen, kk.built, kk.exp = fl[1][1]
            fl[0].set()
    if fl is not None:
        fl[0].wait(30)
        if fl[1] is None:                                    # the shared build failed: build alone
            lst, seen, at, exp = tool_list._build(None, me, coll); fl = [None, (tool_list._hash(lst), (seen, at, exp))]
        base, fresh = fl[1]
    h.send_response(200)
    h.send_header("Content-Type", "text/event-stream"); h.send_header("Cache-Control", "no-store"); h.send_header("X-Content-Type-Options", "nosniff")
    h.end_headers(); h.close_connection = True
    try: h.wfile.write(b": open\n\n"); h.wfile.flush()
    except (BrokenPipeError, ConnectionResetError, OSError): return
    sock = getattr(h, "connection", None)
    if sock is not None:
        sock.setblocking(False); held.keep(sock)
    fitting, open_node = fitting_now(me, coll, session) if session is not None else (None, None)
    st = _Stream(sock, None if sock is not None else h.wfile, key, base, session, open_node, fitting)
    def opened():
        if fresh is not None:                                # the fresh list becomes the key's (when no newer one is there), then the stream joins
            with _HLK:
                kk = _ENTRIES.get(key)
                if kk is None: kk = _ENTRIES[key] = _Key(key, me, coll)
            if not kk.busy: hb.take(kk, base, *fresh)
        hb.add(st, me, coll)
    hb.post(opened)
