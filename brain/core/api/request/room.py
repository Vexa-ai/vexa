"""Room in the memory of this process for what is large. A few large ones that come at once would else end the process, and with it the work of everybody."""

import collections
import contextlib
import threading

from core.api.request.refusal import Refusal

# What is large takes more memory while it is worked at than on the way: for each byte so many at the worst, measured.
JSON_TAKES, FILE_TAKES, ANSWER_TAKES = 32, 6, 4
ROOM = 128_000_000                          # half of the least this process is given: an install as large as one may be, four of the largest writes, or one of the longest answers
NOT_COUNTED = 16 * 1024                     # bytes of a request so small that nobody has to wait for room
ROOM_SECONDS = 10                           # so long one waits for it

ROOMS: collections.Counter = collections.Counter()      # who -> the bytes of memory that what they sent, and what they read, may take now
FREED = threading.Condition()
HERE = threading.local()                    # .who asks on this thread, and .holds: the bytes taken for their answer


@contextlib.contextmanager
def room_for(who, sent, file):
    """* While what was sent is read and worked at."""
    needs = 0 if sent <= NOT_COUNTED else sent * (FILE_TAKES if file else JSON_TAKES)
    _take(who, needs)
    try: yield
    finally: _give_back(who, needs)


def answers(who):
    """* A request of theirs is answered on this thread, from here on until `keeps` says that nothing of it is held any more."""
    HERE.who, HERE.holds = who, 0


def for_answer(longest):
    """* Before so many bytes are read for one answer, and with no connection to the database in one's hand: it may be a wait. Work that answers no request is not counted."""
    if not hasattr(HERE, "who"): return
    _take(HERE.who, longest * ANSWER_TAKES)
    HERE.holds += longest * ANSWER_TAKES


def keeps(bytes):
    """* The answer stands and takes so many bytes now: all else that was taken for it is given back."""
    more = getattr(HERE, "holds", 0) - bytes
    if more <= 0: return
    HERE.holds -= more
    _give_back(HERE.who, more)


def _take(who, needs):
    """Nobody has more than half of the room, but for one single request that needs more."""
    with FREED:
        if needs and not FREED.wait_for(lambda: ROOMS.total() + needs <= ROOM and (not ROOMS[who] or ROOMS[who] + needs <= ROOM // 2), ROOM_SECONDS):
            raise Refusal(503, "busy", "Too much that is large is going on. Ask again in a moment, or for less at once.")
        ROOMS[who] += needs


def _give_back(who, bytes):
    with FREED:
        ROOMS[who] -= bytes
        if not ROOMS[who]: del ROOMS[who]
        FREED.notify_all()
