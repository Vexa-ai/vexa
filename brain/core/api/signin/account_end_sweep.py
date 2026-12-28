"""What happens when a person's own delete is due (account_end.py: how it is started and cancelled).

The queue: the table own_delete (sql/erase/own-deletes.sql), one row a start by its hash, read by an index over the open rows only;
a closed row goes two days after it closed. A start writes its row first, then its own fact; a row no own fact matches (a start that
failed, was cancelled or was followed by another) is closed by the sweep. The sweep wakes at the next row's due, at once after a start
here, and at least every SWEEP_MOST seconds (a start on another replica). For each row due it: closes it if the person is the operator or
in its group (a log line says so); turns a fast start whose mark is gone into a normal one (due at + DELAY); else writes
delete-run, revokes the person's group hooks and ends its connections (connections/hooks.py) and runs core_erase_self as the person,
the same erase the signed act runs.
That erase also removes the person's Grants (the credential service drops their keys) and what automations keep for the person
alone, not a node anyone else may change, see or is a member of, and keeps, with no link to the person, the records of a kind
declared erase.keep:<Kind>. The erase receipt stops the person's cookies at once (erase/__init__.py). A fault is one log line; that
entry is tried again after RETRY_FIRST seconds, then after twice as long each time, RETRY_MOST at the longest.
A delete that failed TELL_AFTER times is told on the operator's node account_end.TELL_KEY, where the operator reads it (delete-failing {person, hash,
tries, error}), and once a day after that while it fails. The log names a delete by its start's hash, which the queue has, and has
nobody's id. Of two processes that sweep one entry one erases and the other leaves it (erase/__init__.py
stopped_first); an erase whose process died is taken up again once its stop is too old.
"""

import threading
import time

from core.api.records import batch
from core.api import erase
from core.api.records import keys
from core.api.request import errors
from core.api.request import backoff
from core.api.request import expiring
from core.api.request import transaction
from core.api.signin import account_end

SWEEP_MOST = 300                  # the longest the sweep sleeps: a start made on another replica waits at most this
RETRY_FIRST, RETRY_MOST = 10, 3600
TELL_AFTER, TELL_AGAIN = 5, 86400 # the failed tries before the operator is told, and the seconds until they are told again
STALE_GRACE = 60                  # a row whose start was not written is closed this long after its due


def due_now(lim=100):
    """[(person, hash, due)]: the open starts whose due has passed, the soonest first; and when the next open start is due (None: none)"""
    with transaction.tx(keys.OPERATOR) as c:
        found = c.execute("SELECT person, start, extract(epoch FROM due) FROM core_own_deletes_due(%s)", (lim,)).fetchall()
        nxt = c.execute("SELECT extract(epoch FROM core_own_delete_next())").fetchone()[0]
    return [(str(p), h, float(due)) for p, h, due in found], (float(nxt) if nxt is not None else None)


def claim(person, h, quick):
    """whether the erase may run: after its claim no cancel is written. A claim is written once, however often the erase is tried"""
    with transaction.tx(person) as c: b = account_end.latest(c, person)
    if b and b.get("kind") == "delete-run" and b.get("hash") == h: return True
    try:
        account_end.own_write(person, {"kind": "delete-run", "fast": quick, "hash": h},
                  lambda b: bool(b) and b.get("kind") in ("delete-start", "delete-run") and b.get("hash") == h)
    except account_end.Stale: return False
    return True


def run_one(person, h, qdue):
    """one open entry whose due has passed -> True when this pass erased the person"""
    if erase.erased(person):
        account_end.close(h)
        return False
    st, due, quick, own_h = account_end.own_state(person)
    if own_h != h:                                                 # the person's own latest fact decides
        if own_h is not None or qdue <= time.time() - STALE_GRACE:  # another act, or a start not written: closed
            account_end.close(h)
        return False
    if st == "deleting" and account_end.operatorish(person):                   # in the operator's group by now: not by this door
        try: account_end.own_write(person, {"kind": "delete-off", "hash": h}, lambda b: bool(b) and b.get("hash") == h)
        except account_end.Stale: pass
        print("own-delete: start %s deletes nobody: its person is the operator or a member of its group by now" % h, flush=True)
        account_end.close(h)
        return False
    if st == "pending":                                            # the queue says due, the person's own start not yet
        return False
    if st == "deleting" and quick and not account_end.fast(person):            # the mark is gone before the claim: a normal delete, from its start
        with transaction.tx(person) as c: b = account_end.latest(c, person)              # (a claim already written is finished: it was decided marked)
        at = b.get("at") if b and type(b.get("at")) is int else int(time.time())
        later = at + account_end.DELAY
        if b and b.get("kind") == "delete-start" and later > time.time():
            try:
                account_end.own_write(person, {"kind": "delete-start", "at": at, "due": later, "fast": False, "hash": h},
                          lambda b: bool(b) and b.get("kind") == "delete-start" and b.get("hash") == h)
            except account_end.Stale: return False
            account_end.queue(person, h, later)
            return False
    if st != "deleting": return False
    if not claim(person, h, quick): return False
    def run():
        with transaction.tx(person) as c: c.execute("SELECT core_erase_self(%s)", (h,)).fetchone()
    erase.stopped_first(person, run, h)      # no hook or connection outlives the person, and no two processes erase one
    account_end.close_later(h, "the erase")
    return True


RETRY = backoff.Backoff(RETRY_FIRST, RETRY_MOST)   # starts whose last try failed, by hash
TOLD = expiring.Expiring()                         # starts the operator was told of, until they are told again


def notice(body):
    """one fact on the operator's node account_end.TELL_KEY, made at the first (a key that is there applies nothing)"""
    batch.write(keys.OPERATOR, [{"op": "node", "key": account_end.TELL_KEY, "body": {"kind": "DeleteQueue"}}])
    batch.write(keys.OPERATOR, [{"op": "fact", "node": keys.sid(account_end.TELL_KEY), "body": body, "source": account_end.SOURCE}])


def tell(person, h, tries, e):
    """tells the operator of a start that failed TELL_AFTER times, and again every TELL_AGAIN seconds while it fails"""
    if tries < TELL_AFTER or h in TOLD: return
    try: notice({"kind": "delete-failing", "person": person, "hash": h, "tries": tries, "error": type(e).__name__})
    except Exception as x: print("own-delete: the operator could not be told that start %s has not run (%s)" % (h, type(x).__name__), flush=True); return
    TOLD.add(h, time.time() + TELL_AGAIN)


def sweep_once():
    """one pass over the starts due -> (the people erased, when the next start is due or None)"""
    n, (found, nxt) = 0, due_now()
    RETRY.only({h for _, h, _ in found})                               # closed meanwhile: forgotten
    for person, h, qdue in found:
        if not RETRY.ready(h): continue
        try:
            n += run_one(person, h, qdue)
            RETRY.passed(h)
        except Exception as e:
            if type(e) is erase.UnderWay: continue                    # another process has it: looked at again in the next pass
            wait, tries = RETRY.failed(h)
            print("own-delete: start %s has not run yet (%s), tried again in %d s" % (h, type(e).__name__, wait), flush=True)
            tell(person, h, tries, e)
    return n, nxt


def sweeper(cfg):
    """the sweep's thread: a pass at the next start's due, at once after a start here, at least every SWEEP_MOST seconds, and
    RETRY_FIRST seconds after a pass that failed or left a start due; a fault is a log line"""
    account_end.DELAY, account_end.MARKER = cfg["delete_delay"], cfg.get("delete_marker")
    def loop():
        sleep = 0
        while True:
            account_end.WAKE.wait(sleep); account_end.WAKE.clear()
            try:
                k, nxt = sweep_once()
                if k: print("own-delete: %d person(s) deleted" % k, flush=True)
                sleep = SWEEP_MOST if nxt is None else min(SWEEP_MOST, max(RETRY_FIRST, nxt - time.time()))
            except Exception as e:
                errors.log_fault("own-delete sweep", e); sleep = RETRY_FIRST
    t = threading.Thread(target=loop, daemon=True, name="own-delete"); t.start()
    return t
