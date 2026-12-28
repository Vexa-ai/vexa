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

from core.api.records import batch
from core.api.records import keys
from core.api.request import errors
from core.api.request import backoff
from core.api.request import transaction
from core.api.signin import needs_above
from core.api.signin import new_account
from core.api.signin import test_people
from core.api.test_doors import accounts_for_tests

TTL = 3600
SWEEP_SECONDS = 60
DUE = """SELECT f.node::text FROM fact f WHERE f.source = %(src)s AND f.by = %(me)s::uuid AND f.body->>'kind' = %(mark)s
           AND f.at <= now() - make_interval(secs => %(ttl)s)
           AND NOT EXISTS (SELECT 1 FROM fact e WHERE e.node = f.node AND e.source = 'erase' AND e.body->>'op' = 'erase')
           AND NOT f.node = ANY (%(skip)s::uuid[]) ORDER BY f.id LIMIT 20"""
RETRY_S = 600
RETRY = backoff.Backoff(RETRY_S, RETRY_S)   # test people whose erase failed in this process


def qualifies(cfg, me, d):
    """the cookie door's owner session is the owner's own, signed in through the allow-list"""
    return bool(cfg and cfg.get("e2e_owner")) and me == cfg["e2e_owner"] and isinstance(d, dict) and d.get("m") == "a" and not d.get("pp")


def start(me, tp, n, session):
    """the marker now, then steps 2 and 3 on their own thread (the press is answered at once)"""
    try:
        if not needs_above.calls.CFG:
            print("test-e2e: no end-to-end account: the broker is not configured", flush=True); return
        batch.write(me, [{"op": "fact", "node": tp, "body": {"kind": test_people.E2E_MARK, "by": me, "n": n}, "source": accounts_for_tests.TEST_SOURCE}])
    except Exception as e:
        print("test-e2e: the end-to-end account was not asked for (%s)" % type(e).__name__, flush=True); return
    threading.Thread(target=_start, args=(me, tp, n, session), daemon=True, name="test-e2e").start()


def _start(me, tp, n, session):
    try:
        d = needs_above.grants.first_grant()
        if not d:
            print("test-e2e: no end-to-end account: account.first_grant is not configured", flush=True); return
        gid = needs_above.grants.write_grant(tp, d, needs_above.grants.expiry(TTL), also=new_account.account_links(tp, d))
        st, a = needs_above.calls.call(needs_above.calls.CFG, "human", tp, session, "POST", "/api/broker-grants/%s/e2e" % gid,
                                 json.dumps({"owner": me}, separators=(",", ":")).encode(), timeout=needs_above.grants.SIGNIN_BROKER_S)
        why = a.get("reason") if isinstance(a, dict) else None
        print("test-e2e: asked the broker: %d %s" % (st, why if isinstance(why, str) and re.fullmatch(r"[a-z_]{1,40}", why) else ""), flush=True)
    except Exception as e:
        print("test-e2e: the end-to-end account was not asked for (%s)" % type(e).__name__, flush=True)


def end(me, tp):
    """before the erase of a test person this module marked (accounts_for_tests.erase_test): the broker ends its key at once and asks for
    its account's deletion (POST /api/broker-grants/<grant>/e2e {owner, end: true}, as the test person). Best effort, never refusing
    the erase: a broker that does not answer leaves both to the hour (the Grant's own expiry, the broker's own TTL)."""
    try:
        if not needs_above.calls.CFG: return
        with transaction.tx(me) as c:
            if c.execute(test_people.MARKED, (tp, accounts_for_tests.TEST_SOURCE, me, test_people.E2E_MARK)).fetchone() is None: return
        d = needs_above.grants.first_grant()
        if not d: return
        st, a = needs_above.calls.call(needs_above.calls.CFG, "human", tp, "erase:" + tp, "POST", "/api/broker-grants/%s/e2e" % needs_above.grants.grant_of(tp, d["connection"], d["automation"]),
                                 json.dumps({"owner": me, "end": True}, separators=(",", ":")).encode(), timeout=needs_above.grants.SIGNIN_BROKER_S)
        why = a.get("reason") if isinstance(a, dict) else None
        print("test-e2e: asked the broker to end: %d %s" % (st, why if isinstance(why, str) and re.fullmatch(r"[a-z_]{1,40}", why) else ""), flush=True)
    except Exception as e:
        print("test-e2e: the end was not asked (%s)" % type(e).__name__, flush=True)


def due(me, skip=()):
    """the owner's e2e test people whose marker is TTL old, not erased and not in skip (read as the owner, who sees what it wrote on them)"""
    with transaction.tx(me) as c:
        return [r[0] for r in c.execute(DUE, {"src": accounts_for_tests.TEST_SOURCE, "me": me, "mark": test_people.E2E_MARK, "ttl": TTL,
                                              "skip": list(skip)}).fetchall()]


def sweep_once(me):
    """one pass: each due test person erased; one whose erase fails is left out of the passes of the next RETRY_S, so people whose
    erase keeps failing never hold back the rest"""
    n = 0
    for tp in due(me, RETRY.waiting()):
        try: st, _ = accounts_for_tests.erase_test(me, tp, "test-e2e-hour")
        except Exception as e: st = None; errors.log_fault("test-e2e sweep", e)                # an erase that raises is a failed one too
        if st == 200: n += 1
        else: RETRY.failed(tp)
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
            except Exception as e: errors.log_fault("test-e2e sweep", e)
    t = threading.Thread(target=loop, daemon=True, name="test-e2e-sweep"); t.start()
    return t
