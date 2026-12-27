"""When a record was last used: the openings of one record by id, gathered in this process and sent once a minute, each caller's own.

Counted, while the core setting life_used is on: GET /v1/node/<id>, and the get_node tool of an agent or a client. Not counted: lists,
searches, several records read in one call (get_nodes), counts and walks; reads the API makes for itself. Writes and statements count in
the database by themselves (records/used.sql). The ids are gathered by caller only so that each batch is sent as its caller and the
database counts only what that caller may see; the database keeps the day, never who.

A row is written at most once a day (core_used), so a minute's batch of a thousand openings of the same records writes nothing more
after their first that day. What a process holds when it stops (up to one minute of openings) is lost: a record that nobody opens again
loses at most one day of its last use. The same loop moves the fill of the days of older records on, whether the setting is on or off."""

import threading
import time

from core.api.records import settings
from core.api.request import transaction

FLUSH_S = 60.0          # how often the gathered openings are sent
FILL_MS = 200           # how long one turn of the fill may write
CHUNK = 1000            # ids in one call
_SEEN = {}              # caller -> ids it opened since the last flush
_LOCK = threading.Lock()


def on():
    """-> whether openings are counted now (life_used, read through the settings this process keeps a few seconds)"""
    return settings.core_setting("life_used") is True


def opened(caller, answer):
    """a record answered to its caller by id -> the same answer, its id gathered while counting is on"""
    if on() and caller and isinstance(answer, dict) and answer.get("id"):
        with _LOCK: _SEEN.setdefault(str(caller), set()).add(str(answer["id"]))
    return answer


def flush():
    """sends what was gathered -> how many rows changed (a record already used today changes none)"""
    with _LOCK:
        seen = dict(_SEEN); _SEEN.clear()
    changed = 0
    for caller, ids in seen.items():
        ids = list(ids)
        for i in range(0, len(ids), CHUNK):
            with transaction.tx(caller) as c:
                changed += c.execute("SELECT core_used(%s::uuid[])", (ids[i:i + CHUNK],)).fetchone()[0]
    return changed


def fill():
    """one turn of the fill of older records' days -> rows passed; 0 once it is done or another process holds it"""
    with transaction.tx(transaction.ALL) as c:
        if not c.execute("SELECT to_regprocedure('core_used_fill_more(numeric)') IS NOT NULL").fetchone()[0]: return 0
        return c.execute("SELECT core_used_fill_more(%s)", (FILL_MS,)).fetchone()[0]


def keep():
    """the loop of one process: a fill turn and the gathered openings, once a minute; a turn that fails is tried at the next"""
    while True:
        time.sleep(FLUSH_S)
        for step in (fill, flush):
            try: step()
            except Exception: pass   # a lost minute of openings is worth less than the request a retry would hold up


def start():
    """starts the loop on a thread of its own; asked once by the server"""
    threading.Thread(target=keep, daemon=True, name="used").start()
