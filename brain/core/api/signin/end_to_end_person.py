"""The person that end-to-end tests sign in as.
Who: only POST /api/auth/test/new (accounts_for_tests.test_door), the cookie door, from a browser session of the provider's sign-in
through the allow-list (mode a, owned_people.owner_session) whose Person is the one this deployment names: BRAIN_TEST_E2E_PERSON, set by
the chart (unset: off, nobody qualifies). Never POST /v1/test-account or the MCP tool (accounts_for_tests.test_new), never an enter link
(test_redeem), never a switch back into a test person made before: those make or enter test people with no end-to-end account.

What (nothing here refuses the sign-in; a fault is one log line):
  1. the marker, written by the owner on the test person before the press is answered, so before its id leaves the core:
     {kind: test-account-e2e, by, n} (source signin). It records which Person pressed; the sweep below finds the test person by
     it; and every door that would let anyone but the owner's own browser act as it refuses it (marked: the test-account tool and
     POST /v1/test-account with a person, enter links and their redeem, a test token's every call);
  then, on its own thread (the press is answered at once):
  2. the test person's Grant on the Connection account.first_grant names, written as the test person exactly as a sign-up's
     (new_account.account_nodes: change for the broker, see for the operator on it and on the account group, see on the Person
     for the Grant's automation), but expiring TTL after its making, so every use of it ends at the hour at the broker;
  3. the broker asked, as the test person (role human, its new session): POST /api/broker-grants/<grant>/e2e {owner}. The broker
     checks the Grant and the owner again and asks the production test-account runner for the account.

The end (sweep, every SWEEP_SECONDS while configured): each test person of the owner whose marker is TTL old or older is erased
as the delete button erases one (accounts_for_tests.erase_test: the owner's fact of it, its hooks revoked, core_erase_self as the test
person). The erase removes its Grant, so the broker ends the key and asks the runner to delete the account.
"""

import json
import re
import threading
import time
import traceback

from core.api.records import batch
from core.api.records import keys
from core.api.request import transaction
from core.api.signin import above
from core.api.signin import new_account
from core.api.signin import accounts_for_tests

TTL = 3600
SWEEP_SECONDS = 60
MARK = "test-account-e2e"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")
DUE = """SELECT f.node::text FROM fact f WHERE f.source = %(src)s AND f.by = %(me)s::uuid AND f.body->>'kind' = %(mark)s
           AND f.at <= now() - make_interval(secs => %(ttl)s)
           AND NOT EXISTS (SELECT 1 FROM fact e WHERE e.node = f.node AND e.source = 'erase' AND e.body->>'op' = 'erase')
           AND NOT f.node = ANY (%(skip)s::uuid[]) ORDER BY f.id LIMIT 20"""
RETRY_S = 600
FAILED: dict = {}   # test person -> when this process may try its erase again (time.monotonic), after an erase that failed
MARKED = "SELECT 1 FROM fact WHERE node = %s::uuid AND source = %s AND by = %s::uuid AND body->>'kind' = %s LIMIT 1"


def owner_of(env):
    """BRAIN_TEST_E2E_PERSON -> the owner's Person id, or None (off). Anything but a lowercase uuid refuses the start."""
    v = (env("BRAIN_TEST_E2E_PERSON") or "").strip()
    if not v: return None
    if not UUID.fullmatch(v): raise SystemExit("refused: BRAIN_TEST_E2E_PERSON is the owner's Person id, a lowercase uuid")
    return v


def qualifies(cfg, me, d):
    """the cookie door's owner session is the owner's own, signed in through the allow-list"""
    return bool(cfg and cfg.get("e2e_owner")) and me == cfg["e2e_owner"] and isinstance(d, dict) and d.get("m") == "a" and not d.get("pp")


def start(me, tp, n, session):
    """the marker now, then steps 2 and 3 on their own thread (the press is answered at once)"""
    try:
        if not above.calls.CFG:
            print("test-e2e: no end-to-end account: the broker is not configured", flush=True); return
        batch.write(me, [{"op": "fact", "node": tp, "body": {"kind": MARK, "by": me, "n": n}, "source": accounts_for_tests.TEST_SOURCE}])
    except Exception as e:
        print("test-e2e: the end-to-end account was not asked for (%s)" % type(e).__name__, flush=True); return
    threading.Thread(target=_start, args=(me, tp, n, session), daemon=True, name="test-e2e").start()


def marked(owner, tp):
    """tp carries the marker its owner wrote: only the owner's own browser acts as it. Read as the owner, who sees what it wrote;
    a read that fails answers True (refuse when unsure)"""
    try:
        with transaction.tx(owner) as c:
            return c.execute(MARKED, (tp, accounts_for_tests.TEST_SOURCE, owner, MARK)).fetchone() is not None
    except Exception:
        return True


def _start(me, tp, n, session):
    try:
        d = above.grants.first_grant()
        if not d:
            print("test-e2e: no end-to-end account: account.first_grant is not configured", flush=True); return
        exp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + TTL))
        batch.write(tp, [{"op": "node", "key": "grant:%s:%s" % (d["connection"], d["automation"]), "as": "t",
                      "body": {"kind": "Grant", "connection": d["connection"], "person": tp, "automation": d["automation"], "expires": exp}},
                     {"op": "link", "src": d["broker"], "dst": "t", "kind": "change"},
                     {"op": "link", "src": keys.OPERATOR, "dst": "t", "kind": "see"},
                     {"op": "link", "src": keys.OPERATOR, "dst": new_account.group_id(tp), "kind": "see"},
                     {"op": "link", "src": d["automation"], "dst": tp, "kind": "see"}])
        gid = new_account.grant_id(tp, d)   # its key's id, as the worker reads it (connections/grants.py, grant_of)
        above.grants.grant_sight(tp, d["connection"], d["automation"])
        st, a = above.calls.call(above.calls.CFG, "human", tp, session, "POST", "/api/broker-grants/%s/e2e" % gid,
                                 json.dumps({"owner": me}, separators=(",", ":")).encode(), timeout=above.grants.SIGNIN_BROKER_S)
        why = a.get("reason") if isinstance(a, dict) else None
        print("test-e2e: asked the broker: %d %s" % (st, why if isinstance(why, str) and re.fullmatch(r"[a-z_]{1,40}", why) else ""), flush=True)
    except Exception as e:
        print("test-e2e: the end-to-end account was not asked for (%s)" % type(e).__name__, flush=True)


def end(me, tp):
    """before the erase of a test person this module marked (accounts_for_tests.erase_test): the broker ends its key at once and asks for
    its account's deletion (POST /api/broker-grants/<grant>/e2e {owner, end: true}, as the test person). Best effort, never refusing
    the erase: a broker that does not answer leaves both to the hour (the Grant's own expiry, the broker's own TTL)."""
    try:
        if not above.calls.CFG: return
        with transaction.tx(me) as c:
            if c.execute(MARKED, (tp, accounts_for_tests.TEST_SOURCE, me, MARK)).fetchone() is None: return
        d = above.grants.first_grant()
        if not d: return
        st, a = above.calls.call(above.calls.CFG, "human", tp, "erase:" + tp, "POST", "/api/broker-grants/%s/e2e" % new_account.grant_id(tp, d),
                                 json.dumps({"owner": me, "end": True}, separators=(",", ":")).encode(), timeout=above.grants.SIGNIN_BROKER_S)
        why = a.get("reason") if isinstance(a, dict) else None
        print("test-e2e: asked the broker to end: %d %s" % (st, why if isinstance(why, str) and re.fullmatch(r"[a-z_]{1,40}", why) else ""), flush=True)
    except Exception as e:
        print("test-e2e: the end was not asked (%s)" % type(e).__name__, flush=True)


def due(me, skip=()):
    """the owner's e2e test people whose marker is TTL old, not erased and not in skip (read as the owner, who sees what it wrote on them)"""
    with transaction.tx(me) as c:
        return [r[0] for r in c.execute(DUE, {"src": accounts_for_tests.TEST_SOURCE, "me": me, "mark": MARK, "ttl": TTL,
                                              "skip": list(skip)}).fetchall()]


def sweep_once(me):
    """one pass: each due test person erased; one whose erase fails is left out of the passes of the next RETRY_S, so people whose
    erase keeps failing never hold back the rest"""
    now = time.monotonic()
    for k in [k for k, u in FAILED.items() if u <= now]: del FAILED[k]
    n = 0
    for tp in due(me, FAILED):
        try: st, _ = accounts_for_tests.erase_test(me, tp, "test-e2e-hour")
        except Exception: st = None; traceback.print_exc()                # an erase that raises is a failed one too
        if st == 200: n += 1
        else: FAILED[tp] = now + RETRY_S
    return n


def sweeper(cfg):
    """the sweep's thread, when this deployment names the owner; one pass every SWEEP_SECONDS, a fault is a log line"""
    me = cfg.get("e2e_owner") if cfg else None
    if not me: return None
    def loop():
        while True:
            time.sleep(SWEEP_SECONDS)
            try:
                k = sweep_once(me)
                if k: print("test-e2e: %d test account(s) erased at the hour" % k, flush=True)
            except Exception: traceback.print_exc()
    t = threading.Thread(target=loop, daemon=True, name="test-e2e-sweep"); t.start()
    return t
