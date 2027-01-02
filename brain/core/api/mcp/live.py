"""The open connections of agents. One thread holds all of them, so a thousand that are quiet cost no more than their sockets."""

import heapq
import itertools
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from core.api.changes import listener
from core.api.mcp import tell
from core.api.nodes import settings
from core.api.request.fault import say_fault
from core.api.request.refusal import Refusal
from core.api.tools import session

PING_SECONDS = 50       # what stands between us and the client closes a connection that is quiet for a minute
LOOK_AGAIN_SECONDS = 2  # many changes at once are one look
LOOKS_AT_ONCE = 2       # so that a change of everything does not take all connections of the database


def open_live(caller, connection):
    """* Holds this connection, without a thread of its own, and comes back at once. `connection`: Open of request/forms; from here on it is closed here.
    Refuses, before anything was sent: 503 busy when as many are open as the Settings allow, in all or for this Account; and as who_am_i does."""
    holder = _holder()
    holder.take_place(caller.account)
    try:
        seen, seconds = tell.look(caller), settings.value_of("live_connection_seconds")
        connection.begin("text/event-stream")
    except BaseException:
        holder.give_place(caller.account)
        raise
    holder.at(0, holder.hold, _Held(caller, connection, seen, time.monotonic() + seconds))


class _Held:
    """One open connection, and what its client last knew."""

    def __init__(self, caller, connection, seen, until):
        self.caller, self.connection, self.seen, self.until = caller, connection, seen, until
        self.to_look = self.closed = False


class _Holder:
    """The thread. Whatever touches `held` runs on it, so nothing there needs a lock."""

    def __init__(self):
        self.held, self.due, self.order, self.more = set(), [], itertools.count(), threading.Condition()
        self.places = Counter()         # Account -> how many it has open. Any thread changes it, under `more`
        self.looks = ThreadPoolExecutor(LOOKS_AT_ONCE, "mcp-look")
        threading.Thread(target=self._run, daemon=True, name="mcp-live").start()
        listener.follow(lambda nodes: self.at(0, self._nodes_changed, nodes))
        session.when_opened(lambda which: self.at(0, self._session_changed, which))

    def take_place(self, account):
        """Counted at once, so that many who come together do not all find the last place free. No single one can take them all."""
        in_all, for_one = settings.value_of("live_connections_most"), settings.value_of("live_connections_caller")     # before the lock: the database may be slow, and all wait for that
        with self.more:
            if self.places.total() >= in_all or self.places[account] >= for_one:
                raise Refusal(503, "busy", "Too many connections are open. Ask again in a moment.")
            self.places[account] += 1

    def give_place(self, account):
        with self.more:
            self.places[account] -= 1
            if not self.places[account]: del self.places[account]

    def at(self, seconds, do, *about):
        """In so many seconds, on the thread. From any thread."""
        with self.more:
            heapq.heappush(self.due, (time.monotonic() + seconds, next(self.order), do, about))
            self.more.notify()

    def _run(self):
        while True:
            with self.more:
                while not self.due or self.due[0][0] > time.monotonic():
                    self.more.wait(self.due[0][0] - time.monotonic() if self.due else None)
                _, _, do, about = heapq.heappop(self.due)
            try: do(*about)
            except Exception as error: say_fault("mcp/live", error, None)

    def hold(self, one):
        self.held.add(one)
        self._ping(one)
        self._look_soon(one)        # what changed between the first look and this moment, nobody has told us
        self.at(one.until - time.monotonic(), self._close, one)

    def _ping(self, one):
        """Only by writing is it seen that a client has gone."""
        if one.closed: return
        if not one.connection.write(b": still here\n\n"): return self._close(one)
        self.looks.submit(self._opened_elsewhere, one)
        self.at(PING_SECONDS, self._ping, one)

    def _close(self, one):
        if one.closed: return
        one.closed = True
        self.held.discard(one)
        self.give_place(one.caller.account)
        one.connection.close()

    def _nodes_changed(self, nodes):
        """nodes: a set of ids; None: it cannot be said which."""
        for one in self.held:
            if nodes is None or one.seen.follows & nodes: self._look_soon(one)

    def _session_changed(self, which):
        for one in self.held:
            if one.caller.session == which: self._look_soon(one)

    def _opened_elsewhere(self, one):
        """The same session may be used at another copy of the API, and that one cannot tell us. So it is asked at each ping."""
        try: same = session.now_in(one.caller) == one.seen.now
        except Exception: same = False          # the look says what is the matter
        if not same: self.at(0, self._look_soon, one)

    def _look_soon(self, one):
        if one.to_look: return
        one.to_look = True
        self.at(LOOK_AGAIN_SECONDS, self.looks.submit, self._look, one)

    def _look(self, one):
        """On a thread of its own, because it asks the database."""
        one.to_look = False         # before the question: what changes while it is asked is looked at again
        if one.closed: return
        try: seen = tell.look(one.caller)
        except Refusal as no:
            if no.status == 503: self._look_soon(one)
            else: self.at(0, self._close, one)      # the key ended, or the session: the client begins anew
            return
        except Exception as error:
            say_fault("mcp/live", error, None)
            return self.at(0, self._close, one)
        self.at(0, self._seen, one, seen)

    def _seen(self, one, seen):
        if one.closed: return
        other, one.seen = seen.tools != one.seen.tools, seen
        if other and not one.connection.write(tell.CHANGED): self._close(one)


_HOLDERS: list = []         # one in a process, begun with the first connection
_ONE = threading.Lock()


def _holder():
    with _ONE:
        if not _HOLDERS: _HOLDERS.append(_Holder())
        return _HOLDERS[0]
