"""What a person's own delete answers: a start past the day's number, a fast start and its mark, and a cancel, whose answer is what stands on
the person's own node. No database: the facts, the queue and the marker's record are stand-ins.
  python3 core/tests/api/signin/test_own_delete.py"""

import contextlib
import io
import json
import os
import sys
import types

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.signin import account_end
from core.api.signin import account_end_sweep as sweep_
from core.tests import client

C = client.Checks()
P, M = "11111111-1111-4111-8111-111111111111", "33333333-3333-4333-8333-333333333333"
FACTS, QUEUE, STARTED, RECORD, BROKEN = [], [], [0], [None], set()
COUNTED, REFUSING, DAY = {"count_only": True}, {"count_only": False}, 86400


class Db:
    """answers the statements of account_end.py by their text"""
    def execute(s, sql, args=None):
        if sql == account_end.OWN_FACTS:
            if "read" in BROKEN: raise RuntimeError("no database")
            s.r = (FACTS[-1],) if FACTS else None
        elif sql == "SELECT n, last FROM core_own_delete_starts(%s)": s.r = (STARTED[0], "the last hash")
        elif sql == account_end.MARK: s.r = RECORD[0]
        else: raise AssertionError(sql)
        return s
    def fetchone(s): return s.r


def own_write(person, body, expect):
    if not expect(FACTS[-1] if FACTS else None): raise account_end.Stale()
    if "write" in BROKEN: raise RuntimeError("no database")
    FACTS.append(body)
    if "answer" in BROKEN: raise RuntimeError("the answer was lost")
    if "then no read" in BROKEN: BROKEN.add("read"); raise RuntimeError("the answer was lost")


def queue(person, h, due, mark=None):
    if "queue" in BROKEN: raise RuntimeError("no database")
    QUEUE.append(dict({"kind": "due", "hash": h, "due": due}, **({"mark": mark} if mark else {})))


def close(h):
    if "queue" in BROKEN: raise RuntimeError("no database")
    QUEUE.append({"kind": "closed", "hash": h})


account_end.transaction = types.SimpleNamespace(tx=lambda person: contextlib.nullcontext(Db()))
account_end.own_write, account_end.queue, account_end.close = own_write, queue, close
account_end.operatorish = lambda person: False
account_end.keys = types.SimpleNamespace(OPERATOR="op", sid=lambda key: "queue", key_id=lambda person, key: "record")
account_end.admit = types.SimpleNamespace(after_erase=lambda person: None)


def said(run):
    """(what it answered, what it logged)"""
    out = io.StringIO()
    with contextlib.redirect_stdout(out): r = run()
    return r, out.getvalue()


def pending(*broken):
    """one delete under way, and what is broken from now on"""
    FACTS.clear(); QUEUE.clear(); BROKEN.clear()
    account_end.start(REFUSING, P, DAY); BROKEN.update(broken)


# ---- the starts of a day ------------------------------------------------------------------------------------------------------
STARTED[0] = account_end.STARTS_DAY
(st, a), log = said(lambda: account_end.start(REFUSING, P, DAY))
C.add("a start past the day's number is refused, and nothing is written", st == 429 and a["state"] == "none" and FACTS == QUEUE == [], (st, a))
C.add("... and logged by the last start, not by the person", "the last hash" in log and "refused" in log and P not in log, log)
(st, a), log = said(lambda: account_end.start(COUNTED, P, DAY))
C.add("where limits only count it goes through, and is logged", st == 200 and a["state"] == "pending" and "not refused" in log, (st, a, log))
C.add("a cancel is never refused for the number", account_end.cancel(P)[0] == 200)
STARTED[0] = account_end.STARTS_DAY - 1
pending()
C.add("a start below it goes through where limits refuse", FACTS[-1]["kind"] == "delete-start" and "mark" not in QUEUE[-1])

# ---- the mark of a fast delete --------------------------------------------------------------------------------------------------
account_end.MARKER = M
RECORD[0] = (M, json.dumps({"kind": "FastDelete", "persons": [P]}), 4, "2026-01-02 03:04:05+00", {"session": "s1"})
FACTS.clear(); QUEUE.clear(); BROKEN.clear()
(st, a), log = said(lambda: account_end.start(COUNTED, P, DAY))
C.add("a fast start logs its hash, the mark's revision, when it was written and in what, and nobody's id",
      a["fast"] and QUEUE[-1]["hash"] in log and "revision 4" in log and "2026-01-02 03:04:05" in log and "s1" in log and P not in log and M not in log, log)
C.add("... and keeps it on the queue entry", QUEUE[-1].get("mark") == {"by": M, "rev": 4, "at": "2026-01-02 03:04:05+00", "cause": {"session": "s1"}}, QUEUE[-1])
RECORD[0] = (P, *RECORD[0][1:])
C.add("a record somebody else wrote marks nobody", not account_end.fast(P))
account_end.MARKER = None

# ---- the cancel ---------------------------------------------------------------------------------------------------------------
pending()
C.add("a cancel is written and closes the entry", account_end.cancel(P)[1]["state"] == "none" and FACTS[-1]["kind"] == "delete-off" and QUEUE[-1]["kind"] == "closed")
pending("queue")
C.add("a cancel whose queue entry fails is a cancel", said(lambda: account_end.cancel(P))[0] == (200, account_end.answer("none", None, False)) and FACTS[-1]["kind"] == "delete-off")
pending("answer")
C.add("a cancel that was written though its answer was lost is a cancel", said(lambda: account_end.cancel(P))[0][0] == 200)
pending("write"); st, a = account_end.cancel(P)
C.add("a cancel that was not written says that the delete stands", st == 503 and a["state"] == "pending" and "still stands" in a["error"], (st, a))
pending("read"); st, a = account_end.cancel(P)
C.add("a state that cannot be read is said to be unread", st == 503 and "could not be read" in a["error"] and "state" not in a, (st, a))
pending("then no read"); st, a = account_end.cancel(P)
C.add("... after the write too", st == 503 and "could not be read" in a["error"], (st, a))
pending(); FACTS.append({"kind": "delete-run", "fast": False, "hash": FACTS[-1]["hash"]}); st, a = account_end.cancel(P)
C.add("a cancel after the claim is refused: the delete has started", st == 409 and a["state"] == "deleting", (st, a))

# ---- what the log says of a delete ----------------------------------------------------------------------------------------------
pending("queue"); h = FACTS[-1]["hash"]
_, log = said(lambda: account_end.cancel(P))
C.add("a queue row that is closed later is logged by its start", h in log and P not in log, log)
sweep_.notice = lambda body: 1 / 0
_, log = said(lambda: sweep_.tell(P, h, sweep_.TELL_AFTER, RuntimeError()))
C.add("a failure the operator could not be told is logged by its start", h in log and P not in log, log)
def refuse(person, h, qdue): raise RuntimeError("the broker refused")
sweep_.run_one, sweep_.due_now = refuse, lambda lim=100: ([(P, h, 0.0)], 0.0)
_, log = said(sweep_.sweep_once)
C.add("a delete that failed is logged by its start", h in log and "tried again" in log and P not in log, log)
C.done("own_delete")
