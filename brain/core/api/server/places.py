"""Who is worked at now, and whose turn is next. Nobody has all the places, so whoever asks for much holds up themselves and not the others."""

import collections
import threading
import time

from core.api.changes.wait import MOST as WAITING_MOST
from core.api.changes.wait import WAITING
from core.api.request import fault
from core.api.request.refusal import Refusal

SHARE_AT_WORK, SHARE_WAITING = 4, 20        # nobody has more than one part in so many of the places
TURN_SECONDS = 2                            # so long one waits for a place before it hears no: a browser that opens the panel asks for some 110 files at once
AT_WORK_MOST = 256                          # requests one process works at: each has a thread
IN_TURN_MOST = 512                          # that wait for a place: each has a thread too, and nothing else. Nobody has more of these than their share either

AT_WORK: set = set()                        # the connections that have a place
IN_TURN: list = []                          # those that wait for one, the first to come first
LATER: set = set()                          # those that wait for something new, and whose answer another thread gives
LOCK = threading.Lock()


def takes_a_place(one, at_once=False) -> bool:
    """Now, or when its turn comes. one: a connection; `who` in it is who it is, and may not be known yet, and `answered` says that its answer goes out now. at_once: however
    many there are."""
    with LOCK:
        if at_once or _may_begin(one, _places_of_each()):
            AT_WORK.add(one)
            return True
        if len(IN_TURN) >= IN_TURN_MOST or one.who is not None and _has_its_share(one.who, IN_TURN, IN_TURN_MOST // SHARE_AT_WORK): return False
        one.turn = threading.Event()
        IN_TURN.append(one)
    one.turn.wait(TURN_SECONDS)
    with LOCK:
        if one in IN_TURN: IN_TURN.remove(one)
        return one in AT_WORK


def is_known(one, who):
    """Whoever has their share already gives this place back, and waits for one of their own."""
    with LOCK:
        has_it = _has_its_share(who, AT_WORK, AT_WORK_MOST // SHARE_AT_WORK)
        one.who = who
    if not has_it: return
    leaves(one)
    if not takes_a_place(one): raise too_much(one)


def leaves(one):
    """Gives its place back. The first in turn who may begin has it then."""
    with LOCK:
        AT_WORK.discard(one)
        if not IN_TURN: return
        has = _places_of_each()
        following = next((other for other in IN_TURN if _may_begin(other, has)), None)
        if following is None: return
        IN_TURN.remove(following)
        AT_WORK.add(following)
        following.turn.set()


def waits_for_news(one) -> bool:
    """It gives its thread back until there is something new. False: this caller has too many that wait already."""
    with LOCK:
        if _has_its_share(one.who, LATER, WAITING_MOST // SHARE_WAITING): return False
        LATER.add(one)
        return True


def comes_back(one) -> bool:
    """There is something new for it. Is there a place, so that it may have a thread again?"""
    with LOCK:
        free = len(AT_WORK) < AT_WORK_MOST
        if free: AT_WORK.add(one)
        return free


def heard_it(one):
    """It has its answer."""
    with LOCK: LATER.discard(one)
    leaves(one)


def all_answered() -> bool:
    """Nobody is worked at, and nobody waits for an answer. Those who only listen are not counted: they begin again elsewhere, from the last they heard."""
    with LOCK: return all(one.listens for one in AT_WORK) and not IN_TURN and not LATER and not WAITING


def too_much(one) -> Refusal:
    """What they hear. The log has the numbers: whether they really asked so much, or something of theirs that is over still counts."""
    with LOCK:
        theirs, waiting = [other for other in AT_WORK if other.who == one.who and not other.answered], sum(other.who == one.who for other in LATER)
        of_all = {"at_work_all": len(AT_WORK), "in_turn_all": len(IN_TURN), "waiting_all": len(LATER)}
    asked = [time.monotonic() - other.began for other in theirs if not other.listens]        # who only listens stays for long, and rightly
    fault.say_numbers("too much at once", one.number, at_work=len(theirs), listening=len(theirs) - len(asked), oldest_seconds=round(max(asked, default=0)), waiting=waiting, **of_all)
    return Refusal(429, "limit", "Too much of yours is going on at once. Wait until some of it is done.", what="at_once")


def _has_its_share(who, those, most): return sum(one.who == who and not one.answered for one in those) >= max(1, most)


def _places_of_each():
    """Without those whose answer goes out now. On a machine with much to do such a thread waits for its turn to end while its caller asks for the next thing already: one browser,
    asking one after another, had 64 of them within three seconds."""
    return collections.Counter(one.who for one in AT_WORK if not one.answered)


def _may_begin(one, has):
    """has: how many places each caller has."""
    return len(AT_WORK) < AT_WORK_MOST and (one.who is None or has[one.who] < max(1, AT_WORK_MOST // SHARE_AT_WORK))
