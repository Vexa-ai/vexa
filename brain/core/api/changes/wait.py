"""Waiting for a change without holding a thread.

Whoever waits is kept here as a Waits, and its thread goes. One thread looks, four times a second, whose turn it is; a few others look for them and
answer. An agent waits here too, by a Tool: whoever follows a Node sleeps until it changed.
"""

import contextlib
import functools
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from core.api.changes import listener
from core.api.request import fault, time_limit
from core.api.request.refusal import BUSY, FAULT, Refusal

TURN = 0.25                 # seconds; nobody is looked for more often, however much changes
MOST = 5000                 # who may wait in one process: each holds a connection open
AT_ONCE = 8                 # looks that ask the database at one time

LOCK = threading.Lock()
WAITING: set = set()        # every Waits that was handed over and is not answered yet
BY_NODE: dict = {}          # a Node -> those who wait for it. None -> those who wait for any
LOOKS_ROUND = threading.Event()     # the one thread that looks whose turn it is, runs


def wait_for_change(nodes, seconds, look) -> "Waits":
    """* Comes back as soon as something changed. `look` is asked at once, then when one of the Nodes changed, and once more at the end; what it
    gives is the answer, and None means: nothing for this caller, wait on. `nodes` None: any."""
    _follow()
    return Waits(look, seconds, None, [None] if nodes is None else nodes)


def wait_for(look, seconds, every=None) -> "Waits":
    """* The same for what is no Node. Waits.wake() says that something is there; `every`: look at least so often."""
    return Waits(look, seconds, every, [])


class Waits:
    """An answer that is not there yet. A function hands it back; the server hands it over and answers when it is time."""

    def __init__(self, look, seconds, every, nodes):
        if len(WAITING) >= MOST: raise Refusal(503, "busy", "Too many wait here now. Ask again in a moment.")
        self._look, self._every, self._nodes = look, every, nodes
        self._until = time.monotonic() + time_limit.may_wait(seconds)
        self._due = self._until
        self._woken = self._looking = False
        self._instead, self._forms, self._ends, self._answer = None, [], [], None

    def then(self, form, refused=None) -> "Waits":
        """The answer goes through `form`, one after another. A Refusal goes through `refused`, when there is one, and then is an answer."""
        self._forms.append((form, refused))
        return self

    def otherwise(self, value) -> "Waits":
        """What is answered when the time is over and there was nothing. It goes through every form too."""
        self._instead = value
        return self

    def at_end(self, do) -> "Waits":
        """`do` is called once when the wait is over, however it ended."""
        self._ends.append(do)
        return self

    def wake(self) -> None:
        """Look now. From any thread."""
        self._woken = True

    def hand_over(self, answer) -> None:
        """For the server: `answer` is called once, with the answer or with a Refusal, on one of the few threads."""
        self._answer = answer
        self._looking = True                    # the first look comes at once; what changes from here on wakes
        with LOCK:
            WAITING.add(self)
            for node in self._nodes: BY_NODE.setdefault(node, set()).add(self)
            looked_after = LOOKS_ROUND.is_set() or _begins(threading.Thread(target=answer_woken, daemon=True, name="waits"))
            if looked_after: LOOKS_ROUND.set()
        if looked_after: _look_soon(self)
        else: self._over(self._formed(Refusal(503, *BUSY)))

    def _turn(self):
        """One look. Either there is an answer, or it waits on."""
        last = time.monotonic() >= self._until or time_limit.STOPPING       # asked before the look, so that a change of just now is in it
        time_limit.begin()
        try: value = self._look()
        except Exception as error: value = _as_refusal(error)
        if value is None and not last:
            self._due = self._until if self._every is None else min(self._until, time.monotonic() + self._every)
            self._looking = False
            return
        self._over(self._formed(self._instead if value is None else value))

    def _formed(self, value):
        """The answer or a Refusal, through each form once. What one of them refuses goes on to the next ones."""
        for form, refused in self._forms:
            try:
                if not isinstance(value, Refusal): value = form(value)
                elif refused: value = refused(value)
            except Exception as error: value = _as_refusal(error)
        return value

    def _over(self, value):
        with LOCK:
            WAITING.discard(self)
            for node in self._nodes:
                BY_NODE.get(node, set()).discard(self)
                if not BY_NODE.get(node): BY_NODE.pop(node, None)
        for do in (functools.partial(self._answer, value), *self._ends):
            try: do()
            except Exception as error: fault.say_fault("wait", error, None)     # a client that is gone holds up nobody


def answer_woken():
    """Answers those who were woken a few at a time, so that a thousand do not ask the database in one moment. It ends when nobody waits."""
    while True:
        time.sleep(TURN)
        now, stopping = time.monotonic(), time_limit.STOPPING
        with LOCK:
            if not WAITING:
                LOOKS_ROUND.clear()
                return
            turn = [one for one in WAITING if not one._looking and (one._woken or stopping or now >= one._due)]
            for one in turn: one._looking, one._woken = True, False
        for one in turn: _look_soon(one)


def _look_soon(one):
    """When no thread can begin, it is looked for in the next round, or by one that runs already. Whoever is never looked for again would be counted as waiting until this process ends."""
    try: few = _few()
    except RuntimeError: one._looking, one._woken = False, True
    else:
        with contextlib.suppress(RuntimeError): few.submit(one._turn)       # it stands in the line before another thread is begun


def _begins(thread) -> bool:
    """False: this process has no more threads or no memory for one."""
    try: thread.start()
    except RuntimeError: return False
    return True


@functools.lru_cache(maxsize=1)
def _few():
    """With one that runs, so that whatever is put into the line is taken."""
    few = ThreadPoolExecutor(AT_ONCE, "look")
    few.submit(int)
    return few


@functools.lru_cache(maxsize=1)
def _follow():
    """Once in a process: whoever waits for a Node hears from the listener."""
    listener.follow(_wake)


def _wake(nodes):
    """None: it cannot be said which changed, so everybody looks."""
    with LOCK:
        for node in (BY_NODE if nodes is None else (None, *nodes)):
            for one in BY_NODE.get(node, ()): one.wake()


def _as_refusal(error):
    known = isinstance(error, Refusal)
    if not known or error.status == 500: fault.say_fault("wait", error, None)
    return error if known else Refusal(500, *FAULT)
