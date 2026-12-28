"""Who wakes: the readers that wait for changes, and whoever follows them in this process.

A waiting reader (stream/changes.py stream, server/waiting.py) registers here on the nodes it reads, or on every node. When the listener
names nodes that changed, their waiters are woken: an event is set, and nothing is read for them here. A woken reader reads the stream as
its own caller, so what it may see is judged there, never here. Waking holds no database connection and never blocks.
"""

import json
import sys
import threading
import time


class Waiter:
    """one waiting reader: its event, and what to call when it keeps no thread (on the listener's thread; it must not block)"""
    __slots__ = ("ev", "nodes", "told")
    def __init__(s, nodes): s.ev, s.nodes, s.told = threading.Event(), nodes, None

    def wake(s):
        s.ev.set()                         # the event first, then the call: tell() below sets the call first and then looks at the event
        if s.told is not None: s.told()

    def tell(s, fn):
        """from now on call fn at a wake; a wake that came before is told at once, so none falls between"""
        s.told = fn
        if s.ev.is_set(): fn()


class Waking:
    """the waiters of one process by node, and who is told of changed nodes and of moved tools"""
    def __init__(s):
        s.lk = threading.Lock()
        s.by_node, s.every = {}, set()     # node id -> waiters on it; waiters on every node (nodes=None)
        s.node_subs, s.tool_subs = [], []  # fn(nodes or None) for each tick that named nodes; fn() each time the tools moved
        s.tools_ver = 0                    # moves by one each time anyone's tool list may have moved
        s.wakes = 0
        s.failed, s._said = 0, 0.0         # subscribers that raised, and when that was last said

    def register(s, nodes):
        w = Waiter(tuple(nodes) if nodes else None)
        with s.lk:
            if w.nodes is None: s.every.add(w)
            else:
                for n in w.nodes: s.by_node.setdefault(n, set()).add(w)
        return w

    def unregister(s, w):
        with s.lk:
            if w.nodes is None: s.every.discard(w); return
            for n in w.nodes:
                ws = s.by_node.get(n)
                if ws is not None:
                    ws.discard(w)
                    if not ws: del s.by_node[n]

    def subscribe_nodes(s, fn):
        """fn(nodes) is called (on the listener thread; it must not block) with the changed node ids of each tick, None for 'any'"""
        with s.lk:
            if fn not in s.node_subs: s.node_subs.append(fn)

    def subscribe_tools(s, fn):
        """fn() is called (on the listener thread; it must not block) each time tools_ver moves"""
        with s.lk:
            if fn not in s.tool_subs: s.tool_subs.append(fn)

    def wake(s, nodes):
        """wakes the waiters on these nodes (None: every waiter) and tells the subscribers; never blocks"""
        with s.lk:
            ws = set(s.every)
            if nodes is None: ws = ws.union(*s.by_node.values())
            else:
                for n in nodes: ws |= s.by_node.get(n, set())
            subs = list(s.node_subs)
        for w in ws: w.wake()
        s.wakes += len(ws)
        for fn in subs:
            try: fn(nodes)
            except Exception as e: s._fail(fn, e)

    def tools_moved(s):
        """anyone's tool list may have moved: tools_ver goes up by one and the tool subscribers are told"""
        with s.lk: s.tools_ver += 1; subs = list(s.tool_subs)
        for fn in subs:
            try: fn()
            except Exception as e: s._fail(fn, e)

    def _fail(s, fn, e):
        """a subscriber raised: the others are still told; counted, and said on stderr at most once a minute"""
        s.failed += 1
        if time.monotonic() - s._said > 60:
            s._said = time.monotonic()
            print(json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "wake": "a subscriber failed",
                              "who": repr(fn), "error": type(e).__name__, "failed": s.failed}), file=sys.stderr, flush=True)
