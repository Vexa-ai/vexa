"""When a record was last used: the openings of one record by id, gathered in this process and sent once a minute, each caller's own.

Counted: GET /v1/node/<id>, and the get_node tool of an agent or a client. Not counted: lists, searches, several records read in one
call (get_nodes), counts and walks; reads the API makes for itself. Writes and statements count in the database by themselves
(records/life.sql). The ids are gathered by caller only so that each batch is sent as its caller and the database counts only what that
caller may see; the database keeps the day, never who.

A row is written at most once a day (core_used), so a minute's batch of a thousand openings of the same records writes nothing more
after their first that day. What a process holds when it stops (up to one minute of openings) is lost: a record that nobody opens again
loses at most one day of its last use."""

import psycopg
import threading
import time

from core.api.request import errors
from core.api.request import transaction

FLUSH_S = 60.0          # how often the gathered openings are sent
CHUNK = 1000            # ids in one call
SEEN_MAX = 200_000      # ids held between two flushes; an opening past it is dropped and counted
_SEEN = {}              # caller -> ids it opened since the last flush
_AGAIN = {}             # caller -> ids the database did not take last minute: sent once more
DROPPED = [0]           # openings dropped (past SEEN_MAX, or after a second refusal) since the process began
_N = [0]                # ids in _SEEN
_LOCK = threading.Lock()


def opened(caller, answer):
    """a record answered to its caller by id -> the same answer, its id gathered while counting is on"""
    if caller and isinstance(answer, dict) and answer.get("id"):
        with _LOCK:
            if _N[0] < SEEN_MAX:
                ids = _SEEN.setdefault(str(caller), set()); n = len(ids); ids.add(str(answer["id"])); _N[0] += len(ids) - n
            else: DROPPED[0] += 1
    return answer


def flush():
    """sends what was gathered -> how many rows changed (a record already used today changes none). A batch the database does not
    take is put back once, to be sent with the next minute's; one refused twice is dropped, counted in DROPPED and said in the log."""
    with _LOCK:
        seen = dict(_SEEN); _SEEN.clear(); _N[0] = 0
        again = dict(_AGAIN); _AGAIN.clear()
    changed = 0
    for caller in set(seen) | set(again):
        ids = sorted(seen.get(caller, set()) | again.get(caller, set()))
        for i in range(0, len(ids), CHUNK):
            part = ids[i:i + CHUNK]
            try:
                with transaction.tx(caller) as c: changed += c.execute("SELECT core_used(%s::uuid[])", (part,)).fetchone()[0]
            except (psycopg.Error, errors.Fail) as e:
                late = [x for x in part if x in again.get(caller, ())]
                with _LOCK: _AGAIN.setdefault(caller, set()).update(x for x in part if x not in again.get(caller, ()))
                if late:
                    DROPPED[0] += len(late)
                    print("used: %d openings dropped after a second refusal (%s); %d in all" % (len(late), type(e).__name__, DROPPED[0]), flush=True)
    return changed


def keep():
    """the loop of one process: the gathered openings, once a minute. A fault of the code is said in the log, and the loop goes on"""
    while True:
        time.sleep(FLUSH_S)
        try: flush()
        except Exception as e: print("used: the flush failed (%s: %s)" % (type(e).__name__, e), flush=True)


def start():
    """starts the loop on a thread of its own; asked once by the server"""
    threading.Thread(target=keep, daemon=True, name="used").start()
