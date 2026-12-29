"""A person deletes themselves, from their own browser session.
  GET  /api/auth/delete                 -> {"state": "none"|"pending"|"deleting", "due_at": <ISO time or null>, "fast": <bool>}
  POST /api/auth/delete?confirm=delete  -> starts it: due DELAY seconds later (the deployment's BRAIN_DELETE_DELAY_SECONDS, at least
                                           DELAY_LEAST), or at once for a person the marker's fast record names; the answer is the state;
                                           429 after STARTS_DAY starts in a day, where the deployment's limits refuse (else logged only)
  POST /api/auth/delete/cancel          -> back to none until the sweep has taken it; 409 once it has; 503 says that the delete stands,
                                           or that it could not be read whether it does. A cancel is never refused for its number: the
                                           starts bound it

May start: a live session of the provider's sign-in (mode a or c), not one signed in with a code, not the operator or a member of the
operator's group (one leaves the group first: no operator deletes itself with one press). The sweep checks the group again before it erases.

The state is facts on the person's own node (source signin): delete-start {at, due, fast, hash}, delete-off {hash}, delete-run
{fast, hash}. Every write of these is made under one lock per person (pg_advisory_xact_lock, in the write's own transaction) and reads the
person's latest fact again under it, so a cancel and the sweep do not both win: the sweep erases only after its delete-run is
written on a start no cancel followed, and a cancel is written only on a start no delete-run followed.

The queue: the table own_delete (sql/erase/own-deletes.sql), one row a start by its hash; a start writes its row first, then its own
fact. What happens when a start is due: own_delete_sweep.py.

The fast mark: the record at the marker's own key FAST_KEY (node id key_id(<marker>, FAST_KEY)), {"kind": "FastDelete",
"persons": [<person id>, ...]} (a person's first id: the mark follows that sign-in to each next generation, admit.after_erase), where the
marker is the one Person the deployment names (BRAIN_FAST_DELETE_MARKER), trusted only while its current revision was written by that
Person (node.by is stamped on every edit). It does not mark the marker, the operator or a member of the operator's group. No marker, no
record, or a revision by anyone else: nobody is marked, every delete waits DELAY. A fast start logs the mark's current revision, when it was
written and in which run or tool session, and keeps the same on its queue entry, with who wrote it.
"""

import hashlib
import json
import os
import re
import threading
import time

from core.api.records import batch
from core.api import erase
from core.api.records import keys
from core.api.records import writers
from core.api.request import errors
from core.api.request import transaction
from core.api.signin import admit

SOURCE = "signin"
TELL_KEY = "operator:delete-queue"         # the operator's node where a delete that keeps failing is told
FAST_KEY = "fast-delete"
STARTS_DAY = 10                             # a person's own starts in a day
DELAY_DEFAULT = 7 * 86400
DELAY_LEAST = 86400                          # a normal delete always waits a day at least: only the fast mark skips the wait
DELAY_MAX = 90 * 86400
DELAY = DELAY_DEFAULT   # the deployment's, set at start (sweeper)
MARKER = None                              # the Person whose own record marks (BRAIN_FAST_DELETE_MARKER), set at start
OWN_FACTS = ("SELECT body FROM fact WHERE node = %s::uuid AND source = %s AND by = %s::uuid "
             "AND body->>'kind' IN ('delete-start', 'delete-off', 'delete-run') ORDER BY at DESC, id DESC LIMIT 1")
# the marker's record as it is now, and the change record of its current revision: when it was written, and in which run or tool session
MARK = ("SELECT n.by, n.body, n.rev, f.at, f.body->'cause' FROM node n LEFT JOIN LATERAL (SELECT at, body FROM fact WHERE node = n.id "
        "AND source = 'core' AND body->>'op' IN ('node.create', 'node.edit') AND body->>'rev' = n.rev::text ORDER BY id DESC LIMIT 1) f ON true "
        "WHERE n.id = %s::uuid")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")


class Stale(Exception):
    """under the lock, the person's latest fact is not the one this write expects: nothing is written"""


def delay_of(env):
    """BRAIN_DELETE_DELAY_SECONDS -> whole seconds DELAY_LEAST..DELAY_MAX; unset: DELAY_DEFAULT; anything else refuses the start"""
    v = (env("BRAIN_DELETE_DELAY_SECONDS") or "").strip()
    if not v: return DELAY_DEFAULT
    if not re.fullmatch(r"[0-9]{1,8}", v) or not DELAY_LEAST <= int(v) <= DELAY_MAX:
        raise SystemExit("refused: BRAIN_DELETE_DELAY_SECONDS is whole seconds, %d..%d" % (DELAY_LEAST, DELAY_MAX))
    return int(v)


def marker_of(env):
    """BRAIN_FAST_DELETE_MARKER -> the one Person whose own record marks, or None (no fast mark). Anything but a lowercase uuid
    refuses the start"""
    v = (env("BRAIN_FAST_DELETE_MARKER") or "").strip()
    if not v: return None
    if not UUID.fullmatch(v): raise SystemExit("refused: BRAIN_FAST_DELETE_MARKER is a Person id, a lowercase uuid")
    return v


def iso(t): return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)) if t else None


def operatorish(person):
    return person == keys.OPERATOR or bool(writers.op_member(person))


def mark_of(person):
    """the mark of a person whose delete is fast: {"by", "rev", "at", "cause"} of the record's current revision; None: not marked.
    The marker's own record names this person, or the sign-in it names signs in again as this person (admit.after_erase: the
    next generation of an erased one, so the mark follows a fast-deleted sign-in to its next sign-up), and the record's current
    revision is the marker's. Any fault: not marked"""
    if not MARKER or person == MARKER or operatorish(person): return None
    try:
        with transaction.tx(MARKER) as c: r = c.execute(MARK, (keys.key_id(MARKER, FAST_KEY),)).fetchone()
        if not r or str(r[0]) != MARKER: return None
        b = json.loads(r[1])
        if not isinstance(b, dict) or b.get("kind") != "FastDelete" or not isinstance(b.get("persons"), list): return None
        named = [x for x in b["persons"] if isinstance(x, str)][:50]
        if person not in named and not any(admit.after_erase(x) == person for x in named): return None
        return {"by": str(r[0]), "rev": r[2], "at": str(r[3]) if r[3] else None, "cause": r[4]}
    except Exception:
        return None


def fast(person): return mark_of(person) is not None


def lock(c, person):
    c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("own-delete:" + person,))


def latest(c, person):
    r = c.execute(OWN_FACTS, (person, SOURCE, person)).fetchone()
    b = r[0] if r else None
    if isinstance(b, str): b = json.loads(b)
    return b if isinstance(b, dict) else None


def state_of(b):
    """the person's latest delete fact -> (state, due, fast, hash)"""
    if not b or b.get("kind") == "delete-off": return "none", None, False, None
    due = b.get("due") if type(b.get("due")) is int else None
    if b.get("kind") == "delete-run": return "deleting", due, bool(b.get("fast")), b.get("hash")
    return ("deleting" if due is not None and due <= time.time() else "pending"), due, bool(b.get("fast")), b.get("hash")


def own_state(person):
    with transaction.tx(person) as c:
        return state_of(latest(c, person))


def answer(state, due, quick, me=None):
    a = {"state": state, "due_at": iso(due), "fast": bool(quick)}
    if me is not None and MARKER and me == MARKER: a["marker"] = True    # the viewer is the one Person whose record marks
    return a


def queue(person, h, due, mark=None):
    """the start h is looked at from `due` (epoch seconds) on; a later due moves it on, a closed start stays closed"""
    with transaction.tx(keys.OPERATOR) as c:
        c.execute("SELECT core_own_delete_due(%s, %s, to_timestamp(%s), %s)", (h, person, due, json.dumps(mark) if mark else None))


def close(h):
    """looking at the start h is over"""
    with transaction.tx(keys.OPERATOR) as c: c.execute("SELECT core_own_delete_close(%s)", (h,))


def close_later(h, why):
    """closes a start whose outcome stands already: a fault is a log line, and the sweep closes it later"""
    try: close(h)
    except Exception as e: print("own-delete: %s of start %s stands, its queue row is closed later (%s)" % (why, h, type(e).__name__), flush=True)


def own_write(person, body, expect):
    """write one delete fact on the person's own node, as the person, under the person's lock, only while expect(latest) is true"""
    def pre(c):
        lock(c, person)
        if not expect(latest(c, person)): raise Stale()
    batch.write(person, [{"op": "fact", "node": person, "body": body, "source": SOURCE}], pre=pre)


def hold(person, mark, h):
    """an erase (erase/__init__.py stopped_first) about to end what is the person's outside the brain, under its stop `mark`: its queue entry
    and the person's own delete-run naming the stop, so the stop no longer lapses, no cancel follows, and this sweep runs the erase again
    should its process or its transaction die; written once for an erase, which a stop made anew keeps. UnderWay when the stop is no longer
    this erase's. The operator and members of its group are refused here, before anything outside: the sweep erases none of them"""
    if operatorish(person): raise errors.Fail(403, "the operator and members of its group leave the group first")
    with transaction.tx(person) as c: b = latest(c, person)
    if b and b.get("kind") == "delete-run" and b.get("hash") == h and "stop" in b: return
    queue(person, h, int(time.time()))
    def pre(c):
        lock(c, person)
        last = erase.last_stop(c, person)
        if not (last and last[0] == mark and last[1]): raise erase.UnderWay()
    batch.write(person, [{"op": "fact", "node": person, "body": {"kind": "delete-run", "fast": False, "hash": h, "stop": mark}, "source": SOURCE}], pre=pre)


def may(d, me):
    """None when this session may delete its person, else (status, why)"""
    if not d or d.get("m") not in ("a", "c") or d.get("pp"): return 403, "only your own sign-in deletes you"
    if operatorish(me): return 403, "the operator and members of its group leave the group first"
    return None


def many(cfg, me):
    """whether this person's starts of the last day refuse another: counted always, refused only where the deployment's limits refuse"""
    with transaction.tx(keys.OPERATOR) as c: n, last = c.execute("SELECT n, last FROM core_own_delete_starts(%s)", (me,)).fetchone()
    if n < STARTS_DAY: return False
    print("own-delete: one person started %d deletes in a day, the last is start %s (%s)" % (n, last, "not refused" if cfg["count_only"] else "refused"), flush=True)
    return not cfg["count_only"]


def start(cfg, me, delay):
    """-> (status, answer). A delete already started answers its state again"""
    st, due, quick, h = own_state(me)
    if st != "none": return 200, answer(st, due, quick)
    if many(cfg, me): return 429, {"error": "you started and cancelled this too often today: nothing was started, try again tomorrow", **answer("none", None, False)}
    mark = mark_of(me); quick = mark is not None
    now = int(time.time()); due = now if quick else now + delay
    act = json.dumps({"v": 1, "act": "erase", "of": me, "by": me, "door": "own-delete", "at": now, "n": os.urandom(16).hex()},
                     sort_keys=True, separators=(",", ":"))          # n: two starts in one second are two acts, two hashes
    h = hashlib.sha256(act.encode()).hexdigest()
    if mark: print("own-delete: start %s is fast, by the mark's revision %s, written at %s in %s"
                   % (h, mark["rev"], mark["at"], json.dumps(mark["cause"]) if mark["cause"] else "no run or session"), flush=True)
    # the queue first: an entry no start of the person's follows is closed
    queue(me, h, due, mark)
    try:
        own_write(me, {"kind": "delete-start", "at": now, "due": due, "fast": quick, "hash": h},
                  lambda b: b is None or b.get("kind") == "delete-off")
    except Stale:
        st, due, quick, _ = own_state(me)
        return 200, answer(st, due, quick)
    WAKE.set()
    return 200, answer("deleting" if due <= now else "pending", due, quick)


UNREAD = {"error": "it could not be read whether the delete is cancelled: it may still stand, look again"}


def cancel(me):
    """-> (status, answer). What stands on the person's own node decides the answer, never the queue entry or a write whose answer was lost"""
    try: st, _, _, h = own_state(me)
    except Exception: return 503, dict(UNREAD)
    if st == "none": return 200, answer("none", None, False)
    try:
        own_write(me, {"kind": "delete-off", "hash": h}, lambda b: bool(b) and b.get("kind") == "delete-start" and b.get("hash") == h)
    except Exception as e:
        try: st, due, quick, _ = own_state(me)
        except Exception: return 503, dict(UNREAD)
        if st == "deleting" and isinstance(e, Stale): return 409, {"error": "the delete has started", **answer(st, due, quick)}
        if st != "none": return 503, {"error": "the cancel was not recorded: the delete still stands, try again", **answer(st, due, quick)}
    close_later(h, "the cancel")
    return 200, answer("none", None, False)


WAKE = threading.Event()                    # a start made here wakes the sweep (own_delete_sweep.py)
