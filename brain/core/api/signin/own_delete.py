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

The queue: one operator-keyed node, read by its id (QUEUE_KEY: delete-due {person, due, hash}, delete-off, delete-done), not by
facts of a kind across the brain; each pass reads every open entry, however old (OPEN_DUES). A start writes its queue entry first,
then its own fact; an entry no own fact matches (a start that failed, was cancelled or was followed by another) is closed by the
sweep. For each entry due (every SWEEP_SECONDS, or at once after a start) the sweep: closes it if the person is the operator or
in its group (a log line says so); turns a fast start whose mark is gone into a normal one (due at + DELAY); else writes
delete-run, revokes the person's group hooks and ends its connections (connections/hooks.py) and runs core_erase_self as the person,
the same erase the signed act runs.
That erase also removes the person's Grants (the credential service drops their keys) and what automations keep for the person
alone, not a node anyone else may change, see or is a member of, and keeps, with no link to the person, the records of a kind
declared erase.keep:<Kind>. The erase receipt stops the person's cookies at once (records/erase.py). A fault is one log line; that
entry is tried again after RETRY_FIRST seconds, then after twice as long each time, RETRY_MOST at the longest.
A delete that failed TELL_AFTER times is told on the queue node, where the operator reads it (delete-failing {person, hash, tries,
error}), and once a day after that while it fails. The log names a delete by its start's hash, which the queue
node has, and has nobody's id. Of two processes that sweep one entry one erases and the other leaves it (records/erase.py
stopped_first); an erase whose process died is taken up again once its stop is too old.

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
import traceback

from core.api.records import batch
from core.api.records import erase
from core.api.records import keys
from core.api.records import writers
from core.api.request import errors
from core.api.request import transaction
from core.api.signin import admit

SOURCE = "signin"
QUEUE_KEY = "operator:delete-queue"
FAST_KEY = "fast-delete"
SWEEP_SECONDS = 5
RETRY_FIRST, RETRY_MOST = 10, 3600
TELL_AFTER, TELL_AGAIN = 5, 86400           # the failed tries before the operator is told, and the seconds until they are told again
STARTS_DAY = 10                             # a person's own starts in a day: each, and its cancel, stays on the queue node for good
DELAY_DEFAULT = 7 * 86400
DELAY_LEAST = 86400                          # a normal delete always waits a day at least: only the fast mark skips the wait
DELAY_MAX = 90 * 86400
STALE_GRACE = 60                           # an entry whose start was not written is closed this long after its due
DELAY = DELAY_DEFAULT   # the deployment's, set at start (sweeper)
MARKER = None                              # the Person whose own record marks (BRAIN_FAST_DELETE_MARKER), set at start
OWN_FACTS = ("SELECT body FROM fact WHERE node = %s::uuid AND source = %s AND by = %s::uuid "
             "AND body->>'kind' IN ('delete-start', 'delete-off', 'delete-run') ORDER BY id DESC LIMIT 1")
# every open entry of the queue, however old: a delete-due whose hash no delete-off or delete-done of the operator's has closed
OPEN_DUES = ("SELECT max(body->>'person') FILTER (WHERE body->>'kind' = 'delete-due'), "
             "max(CASE WHEN body->>'kind' = 'delete-due' AND jsonb_typeof(body->'due') = 'number' THEN (body->>'due')::numeric END), "
             "body->>'hash' FROM fact WHERE node = %s::uuid AND source = %s AND by = %s::uuid AND body->>'hash' IS NOT NULL "
             "GROUP BY body->>'hash' HAVING bool_or(body->>'kind' = 'delete-due') "
             "AND NOT bool_or(body->>'kind' IN ('delete-off', 'delete-done'))")
# the deletes a person started in the last day, cancelled ones too, as the queue has them, and the last one's hash
STARTS = ("SELECT count(DISTINCT body->>'hash'), (array_agg(body->>'hash' ORDER BY id DESC))[1] FROM fact "
          "WHERE node = %s::uuid AND source = %s AND by = %s::uuid AND body->>'kind' = 'delete-due' AND body->>'person' = %s AND at > now() - interval '1 day'")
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


def queue_id():
    """the queue node's id; the operator creates it once (a key that is there applies nothing)"""
    batch.write(keys.OPERATOR, [{"op": "node", "key": QUEUE_KEY, "body": {"kind": "DeleteQueue"}}])
    return keys.sid(QUEUE_KEY)


def queue(body):
    batch.write(keys.OPERATOR, [{"op": "fact", "node": queue_id(), "body": body, "source": SOURCE}])


def close(person, h, kind):
    """closes a queue entry whose outcome stands already: a fault is a log line, and the sweep closes the entry later"""
    try: queue({"kind": kind, "person": person, "hash": h})
    except Exception as e: print("own-delete: %s of start %s stands, its queue entry is closed later (%s)" % (kind, h, type(e).__name__), flush=True)


def own_write(person, body, expect):
    """write one delete fact on the person's own node, as the person, under the person's lock, only while expect(latest) is true"""
    def pre(c):
        lock(c, person)
        if not expect(latest(c, person)): raise Stale()
    batch.write(person, [{"op": "fact", "node": person, "body": body, "source": SOURCE}], pre=pre)


def hold(person, mark, h):
    """an erase (records/erase.py stopped_first) about to end what is the person's outside the brain, under its stop `mark`: its queue entry
    and the person's own delete-run naming the stop, so the stop no longer lapses, no cancel follows, and this sweep runs the erase again
    should its process or its transaction die; written once for an erase, which a stop made anew keeps. UnderWay when the stop is no longer
    this erase's. The operator and members of its group are refused here, before anything outside: the sweep erases none of them"""
    if operatorish(person): raise errors.Fail(403, "the operator and members of its group leave the group first")
    with transaction.tx(person) as c: b = latest(c, person)
    if b and b.get("kind") == "delete-run" and b.get("hash") == h and "stop" in b: return
    queue({"kind": "delete-due", "person": person, "due": int(time.time()), "hash": h})
    def pre(c):
        lock(c, person)
        last = erase.last_stop(c, person)
        if not (last and last[0] == mark and last[1]): raise erase.UnderWay()
    batch.write(person, [{"op": "fact", "node": person, "body": {"kind": "delete-run", "fast": False, "hash": h, "stop": mark}, "source": SOURCE}], pre=pre)


def may(cfg, d, me):
    """None when this session may delete its person, else (status, why)"""
    if not d or d.get("m") not in ("a", "c") or d.get("pp"): return 403, "only your own sign-in deletes you"
    if operatorish(me): return 403, "the operator and members of its group leave the group first"
    return None


def many(cfg, me):
    """whether this person's starts of the last day refuse another: counted always, refused only where the deployment's limits refuse"""
    op = keys.OPERATOR
    with transaction.tx(op) as c: n, last = c.execute(STARTS, (keys.sid(QUEUE_KEY), SOURCE, op, me)).fetchone()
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
    queue({"kind": "delete-due", "person": me, "due": due, "hash": h, **({"mark": mark} if mark else {})})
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
    close(me, h, "delete-off")
    return 200, answer("none", None, False)


def due_now():
    """[(person, hash, due)]: every open entry of the queue whose due has passed"""
    op = keys.OPERATOR
    with transaction.tx(op) as c:
        found = c.execute(OPEN_DUES, (keys.sid(QUEUE_KEY), SOURCE, op)).fetchall()
    now = time.time()
    return [(p, h, float(due)) for p, due, h in found
            if isinstance(p, str) and UUID.fullmatch(p) and due is not None and float(due) <= now]


def claim(person, h, quick):
    """whether the erase may run: after its claim no cancel is written. A claim is written once, however often the erase is tried"""
    with transaction.tx(person) as c: b = latest(c, person)
    if b and b.get("kind") == "delete-run" and b.get("hash") == h: return True
    try:
        own_write(person, {"kind": "delete-run", "fast": quick, "hash": h},
                  lambda b: bool(b) and b.get("kind") in ("delete-start", "delete-run") and b.get("hash") == h)
    except Stale: return False
    return True


def run_one(person, h, qdue):
    """one open entry whose due has passed -> True when this pass erased the person"""
    if erase.erased(person):
        queue({"kind": "delete-done", "person": person, "hash": h})
        return False
    st, due, quick, own_h = own_state(person)
    if own_h != h:                                                 # the person's own latest fact decides
        if own_h is not None or qdue <= time.time() - STALE_GRACE:  # another act, or a start not written: closed
            queue({"kind": "delete-off", "person": person, "hash": h})
        return False
    if st == "deleting" and operatorish(person):                   # in the operator's group by now: not by this door
        try: own_write(person, {"kind": "delete-off", "hash": h}, lambda b: bool(b) and b.get("hash") == h)
        except Stale: pass
        print("own-delete: start %s deletes nobody: its person is the operator or a member of its group by now" % h, flush=True)
        queue({"kind": "delete-off", "person": person, "hash": h})
        return False
    if st == "pending":                                            # the queue says due, the person's own start not yet
        return False
    if st == "deleting" and quick and not fast(person):            # the mark is gone before the claim: a normal delete, from its start
        with transaction.tx(person) as c: b = latest(c, person)              # (a claim already written is finished: it was decided marked)
        at = b.get("at") if b and type(b.get("at")) is int else int(time.time())
        later = at + DELAY
        if b and b.get("kind") == "delete-start" and later > time.time():
            try:
                own_write(person, {"kind": "delete-start", "at": at, "due": later, "fast": False, "hash": h},
                          lambda b: bool(b) and b.get("kind") == "delete-start" and b.get("hash") == h)
            except Stale: return False
            queue({"kind": "delete-due", "person": person, "due": later, "hash": h})
            return False
    if st != "deleting": return False
    if not claim(person, h, quick): return False
    def run():
        with transaction.tx(person) as c: c.execute("SELECT core_erase_self(%s)", (h,)).fetchone()
    erase.stopped_first(person, run, h)      # no hook or connection outlives the person, and no two processes erase one
    close(person, h, "delete-done")
    return True


WAITING: dict = {}                         # hash -> (not before, on the monotonic clock; the seconds waited): entries whose last try failed
FAILED: dict = {}                          # hash -> [the tries that failed in this process, when the operator was last told (0: never)]


def failed(person, h, e):
    """counts a failed try, and tells it on the queue node after TELL_AFTER of them, then every TELL_AGAIN seconds"""
    f = FAILED.setdefault(h, [0, 0]); f[0] += 1
    if f[0] < TELL_AFTER or f[1] and time.time() - f[1] < TELL_AGAIN: return
    try: queue({"kind": "delete-failing", "person": person, "hash": h, "tries": f[0], "error": type(e).__name__})
    except Exception as x: print("own-delete: the operator could not be told that start %s has not run (%s)" % (h, type(x).__name__), flush=True); return
    f[1] = time.time()


def sweep_once():
    n, found = 0, due_now()
    for h in set(WAITING) - {h for _, h, _ in found}: del WAITING[h]; FAILED.pop(h, None)     # closed meanwhile
    for person, h, qdue in found:
        until, waited = WAITING.get(h, (0, 0))
        if time.monotonic() < until: continue
        try:
            n += run_one(person, h, qdue)
            WAITING.pop(h, None); FAILED.pop(h, None)
        except Exception as e:
            if type(e) is erase.UnderWay: continue                    # another process has it: looked at again in the next pass
            wait = min(RETRY_MOST, waited * 2 or RETRY_FIRST)
            WAITING[h] = (time.monotonic() + wait, wait)
            print("own-delete: start %s has not run yet (%s), tried again in %d s" % (h, type(e).__name__, wait), flush=True)
            failed(person, h, e)
    return n


WAKE = threading.Event()


def sweeper(cfg):
    """the sweep's thread: a pass every SWEEP_SECONDS, or at once after a start; a fault is a log line"""
    global DELAY, MARKER
    DELAY, MARKER = cfg["delete_delay"], cfg.get("delete_marker")
    def loop():
        while True:
            WAKE.wait(SWEEP_SECONDS); WAKE.clear()
            try:
                k = sweep_once()
                if k: print("own-delete: %d person(s) deleted" % k, flush=True)
            except Exception: traceback.print_exc()
    t = threading.Thread(target=loop, daemon=True, name="own-delete"); t.start()
    return t
