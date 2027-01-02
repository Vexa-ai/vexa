"""One stream of the Broker, and one reading of the words behind it, for all in this process who follow the same live thing.

Whoever follows joins what is open, or begins it. A thread of its own opens it, reads it and closes it, so nobody else ever stands still for the Broker: who
follows waits for lines, or is woken by them.
"""

import collections
import json
import math
import threading
import time
import uuid

from core.api.connections.broker import LOST, lines_of, new_number, opened
from core.api.nodes.settings import value_of
from core.api.request import fault
from core.api.request.refusal import Refusal

KEPT = 500                          # lines, for whoever comes a little later: some minutes of a talk
LAGS = 60.0                         # seconds the stream waits for a reader that is behind: a browser that changes its network is back by then
STOPPED = 15.0                      # seconds without taking a line: that one reads no more, and holds up nobody who does
SILENCE = 60                        # seconds without a line: the stream ends, and who still follows begins it anew. The Broker says nothing in between, so a
                                    # line that is lost on the way looks the same as a silent room

LOCK = threading.Lock()
LIVE: dict = {}                     # what is followed -> Live
WORDS: dict = {}                    # (whose key, by which Grant, the Connection, the call, its inputs) -> Words, those somebody wanted in the last minute


def join(asked, reader, after) -> "Live":
    """Follows what is open already, or begins it. after: the last mark this reader has; None: only to be woken."""
    what = json.dumps([asked[word] for word in ("connection", "call", "args", "as", "grant")], sort_keys=True)
    with LOCK:
        live = LIVE.get(what)
        if live and live.takes(reader, after): return live
        mine = Live(what, asked)
        mine.takes(reader, after)
        threading.Thread(target=mine.hear, daemon=True, name="live").start()       # before it is kept: when none can begin, nobody else waits for it
        if not live or live.over: LIVE[what] = mine         # else this one reads on from an older mark, and stays alone
    return mine


class Live:
    def __init__(self, what, asked):
        self.what, self.asked = what, asked
        self.lines: collections.deque = collections.deque()         # (mark, line)
        self.forgotten = 0          # the mark of the last line that is no longer here
        self.readers: dict = {}     # who -> (the last mark they have, when they said so). One who is only woken needs no line, so has them all
        self.wakes: dict = {}       # who -> what wakes them
        self.began, self.no = threading.Event(), None               # .no: the Refusal, when the Broker did not begin it
        self.changed, self.over, self.heard_at = threading.Condition(), False, time.monotonic()

    # ---- who follows

    def takes(self, reader, after) -> bool:
        """Lets one more follow, if every line after that mark is still here."""
        with self.changed:
            if self.over or (after is not None and after < self.forgotten): return False
            self.readers[reader] = (math.inf if after is None else after, time.monotonic())
            return True

    def begun(self):
        """Waits until the Broker has begun it. Refuses when it did not."""
        self.began.wait()                                   # it ends: the thread that hears has a time limit for it
        self.refuse_if_not_begun()

    def refuse_if_not_begun(self):
        if self.no: raise Refusal(self.no.status, self.no.why, self.no.say, **self.no.more)

    def has(self, reader, mark):
        with self.changed:
            if reader in self.readers: self.readers[reader] = (mark, time.monotonic())
            self.changed.notify_all()

    def leave(self, reader):
        """After the last one nobody joins it any more. The thread that hears it closes it, with the next line or after SILENCE."""
        with LOCK, self.changed:
            self.readers.pop(reader, None)
            self.wakes.pop(reader, None)
            self.changed.notify_all()
            if not self.readers and LIVE.get(self.what) is self: del LIVE[self.what]

    def lines_after(self, mark, reader, seconds):
        """What came after this mark, waiting at most so long. None: it is over, or this reader was too far behind and lines are missing."""
        with self.changed:
            self.changed.wait_for(lambda: self.over or reader not in self.readers or self._after(mark), seconds)
            if reader not in self.readers: return None
            return self._after(mark) or (None if self.over else [])

    def counts_anew(self, mark) -> bool:
        """No line here is as new as this mark. The Broker counts from 1 again when it, or its stream, was begun anew: then the mark is of the one before."""
        with self.changed: return bool(self.lines) and self.lines[-1][0] < mark

    def _after(self, mark): return [line for line in self.lines if line[0] > mark]

    def wake_all(self):
        for wake in list(self.wakes.values()): wake()

    # ---- the one thread that hears it

    def hear(self):
        answer = None
        try:
            # Without a mark: the Broker then gives all it still has, and by that it is seen whether it counts anew.
            answer = opened("/stream", {"v": 1, "stream_id": str(uuid.UUID(new_number())), **self.asked}, SILENCE)
            self.began.set()
            for raw in lines_of(answer):
                if not self.readers: break
                self._take(raw)
        except Refusal as no: self.no = no
        except LOST: pass                                   # broken off, or silent for too long: who follows begins it anew
        finally:
            with LOCK:
                if LIVE.get(self.what) is self: del LIVE[self.what]
            with self.changed:
                self.over = True
                self.changed.notify_all()
            self.began.set()
            self.wake_all()
            if answer: answer.close()

    def _take(self, raw):
        try: said = json.loads(raw)
        except ValueError as error: return fault.say_fault("live line", error, None)        # whoever follows lacks this line: it is not to be lost unseen
        if isinstance(said, dict) and type(said.get("mark")) is int and isinstance(said.get("line"), str): self.add(said["mark"], said["line"])

    def add(self, mark, line):
        with self.changed:
            self.lines.append((mark, line))
            self.heard_at = came = time.monotonic()
            self.changed.notify_all()
            while len(self.lines) > KEPT and (behind := [who for who, (has, _) in self.readers.items() if has < self.lines[0][0]]):
                self._wait_for(behind, came)
            while len(self.lines) > KEPT: self.forgotten = self.lines.popleft()[0]
        self.wake_all()

    def _wait_for(self, behind, came):
        """The oldest line has no place any more, and these have not taken it. They have LAGS from the newest line on. One who has taken nothing for STOPPED
        is let go sooner, when somebody else follows closely: else a tab that sleeps would hold up all who listen."""
        time_now = time.monotonic()
        followed_closely = any(has >= self.lines[-2][0] for has, _ in self.readers.values())
        if time_now - came >= LAGS: gone = behind
        elif followed_closely: gone = [who for who in behind if time_now - self.readers[who][1] >= STOPPED]
        else: gone = []
        for who in gone: del self.readers[who]
        if not gone: self.changed.wait(min(STOPPED, came + LAGS - time_now))


def words_of(owner, grant, connection, name, inputs) -> "Words":
    """All that makes an answer another one stands in the key. The inputs too: behind one live thing may stand two meetings that were held in one room."""
    what, time_now = (owner, grant, connection, name, json.dumps(inputs, sort_keys=True)), time.monotonic()
    with LOCK:
        for old in [key for key, words in WORDS.items() if time_now - words.wanted_at > 60]: del WORDS[old]
        words = WORDS.setdefault(what, Words(owner))
        words.wanted_at = time_now
        return words


def apart(every, owner) -> float:
    """Seconds between two readings of the same: the more is read, of all and of this person, the longer. So nobody is refused, and the service is never asked
    too much."""
    with LOCK: of_all, of_one = len(WORDS), sum(key[0] == owner for key in WORDS)
    return max(every, 60 * of_all / value_of("words_reads_a_minute"), 60 * of_one / value_of("words_reads_a_minute_person"))


class Words:
    """What was read last, for all who ask for the same or follow it: many are one question to the service."""

    def __init__(self, owner): self.owner, self.lock, self.read_at, self.answer, self.no = owner, threading.Lock(), -math.inf, None, None

    def at_once(self, every, ask_it):
        """For who asks once: read now, or by somebody else a moment ago."""
        with self.lock:
            if time.monotonic() - self.read_at >= apart(every, self.owner): self._ask(ask_it)
            return self._given()

    def newest(self, live, every, ask_it):
        """What was read last, or None. When it is time, it is read again by a thread of its own, and who follows is woken by that. It is time when a line
        was heard, at most so often, and once more after the last line: the service may write it down a little later."""
        every = apart(every, self.owner)
        if time.monotonic() - self.read_at >= every and self.read_at < live.heard_at + every and self.lock.acquire(blocking=False):
            self.no = None
            try: threading.Thread(target=self._read, args=(live, ask_it), daemon=True, name="words").start()
            except RuntimeError:                # none can begin now: whoever comes next may read
                self.lock.release()
                raise
        return self._given()

    def _read(self, live, ask_it):
        try: self._ask(ask_it)
        finally: self.lock.release()
        live.wake_all()

    def _ask(self, ask_it):
        self.read_at = time.monotonic()
        try: self.answer, self.no = ask_it(), None
        except Refusal as no: self.no = no

    def _given(self):
        if self.no: raise Refusal(self.no.status, self.no.why, self.no.say, **self.no.more)
        return self.answer
