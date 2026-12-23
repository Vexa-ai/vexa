"""test_e2e.py · the owner's end-to-end test account, the core's part.

Who: only POST /api/auth/test/new (signin.test_door), the cookie door, from a browser session of the provider's sign-in through the
allow-list (mode a, signin.owner_session) whose Person is the one this deployment names: BRAIN_TEST_E2E_PERSON, set by the chart
(unset: off, nobody qualifies). Never POST /v1/test-account or the MCP tool (signin.test_new), never an
enter link (signin.test_redeem), never a switch back into a test person made before: those make or enter test people with no
end-to-end account, as before.

What (nothing here refuses the sign-in; a fault is one log line):
  1. the marker, written by the owner on the test person before the press is answered, so before its id leaves the core:
     {kind: test-account-e2e, by, n} (source signin). It records which Person pressed; the sweep below finds the test person by
     it; and every door that would let anyone but the owner's own browser act as it refuses it (marked: the test-account tool and
     POST /v1/test-account with a person, enter links and their redeem, a test token's every call);
  then, on its own thread (the press is answered at once):
  2. the test person's Grant on the Connection account.first_grant names, written as the test person exactly as a sign-up's
     (signin.account_nodes step 1: change for the broker, see for the operator on it and on the account group, see on the Person
     for the Grant's automation), but expiring TTL after now, so every use of it ends at the hour at the broker;
  3. the broker asked, as the test person (role human, its new session): POST /api/broker-grants/<grant>/e2e {owner}. The broker
     checks the Grant and the owner again and asks the production test-account runner for the account (broker e2e_account.py).

The end (sweep, every SWEEP_SECONDS while configured): each test person of the owner whose marker is TTL old or older is erased
as the delete button erases one (signin.erase_test: the owner's fact of it, its hooks revoked, core_erase_self as the test
person). The erase removes its Grant, so the broker ends the key and asks the runner to delete the account.
"""
import json, re, threading, time, traceback

S = None   # the server module (signin.S)
TTL = 3600
SWEEP_SECONDS = 60
MARK = "test-account-e2e"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")
DUE = """SELECT f.node::text FROM fact f WHERE f.source = %(src)s AND f.by = %(me)s::uuid AND f.body->>'kind' = %(mark)s
           AND f.at <= now() - make_interval(secs => %(ttl)s)
           AND NOT EXISTS (SELECT 1 FROM fact e WHERE e.node = f.node AND e.source = 'erase' AND e.body->>'op' = 'erase') ORDER BY f.id LIMIT 20"""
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
    import connections, signin
    try:
        if not connections.CFG:
            print("test-e2e: no end-to-end account: the broker is not configured", flush=True); return
        S.write(me, [{"op": "fact", "node": tp, "body": {"kind": MARK, "by": me, "n": n}, "source": signin.TEST_SOURCE}])
    except Exception as e:
        print("test-e2e: the end-to-end account was not asked for (%s)" % type(e).__name__, flush=True); return
    threading.Thread(target=_start, args=(me, tp, n, session), daemon=True, name="test-e2e").start()


def marked(owner, tp):
    """tp carries the marker its owner wrote: only the owner's own browser acts as it. Read as the owner, who sees what it wrote;
    a read that fails answers True (refuse when unsure)"""
    import signin
    try:
        with (S or signin.S).tx(owner) as c:
            return c.execute(MARKED, (tp, signin.TEST_SOURCE, owner, MARK)).fetchone() is not None
    except Exception:
        return True


def _start(me, tp, n, session):
    import connections, signin
    try:
        d = connections.first_grant()
        if not d:
            print("test-e2e: no end-to-end account: account.first_grant is not configured", flush=True); return
        exp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + TTL))
        S.write(tp, [{"op": "node", "key": "grant:%s:%s" % (d["connection"], d["automation"]), "as": "t",
                      "body": {"kind": "Grant", "connection": d["connection"], "person": tp, "automation": d["automation"], "expires": exp}},
                     {"op": "link", "src": d["broker"], "dst": "t", "kind": "change"},
                     {"op": "link", "src": S.seedkeys.OPERATOR, "dst": "t", "kind": "see"},
                     {"op": "link", "src": S.seedkeys.OPERATOR, "dst": signin.group_id(tp), "kind": "see"},
                     {"op": "link", "src": d["automation"], "dst": tp, "kind": "see"}])
        gid = signin.grant_id(tp, d)                     # its key's id, as the worker reads it (worker.grant_of)
        connections.grant_sight(tp, d["connection"], d["automation"])
        st, a = connections.call(connections.CFG, "human", tp, session, "POST", "/api/broker-grants/%s/e2e" % gid,
                                 json.dumps({"owner": me}, separators=(",", ":")).encode(), timeout=connections.SIGNIN_BROKER_S)
        why = a.get("reason") if isinstance(a, dict) else None
        print("test-e2e: asked the broker: %d %s" % (st, why if isinstance(why, str) and re.fullmatch(r"[a-z_]{1,40}", why) else ""), flush=True)
    except Exception as e:
        print("test-e2e: the end-to-end account was not asked for (%s)" % type(e).__name__, flush=True)


def end(me, tp):
    """signin.erase_test, before the erase of a test person this module marked: the broker ends its key now and asks for its
    account's deletion (POST /api/broker-grants/<grant>/e2e {owner, end: true}, as the test person). Best effort, never refusing
    the erase: a broker that does not answer leaves both to the hour (the Grant's own expires, the broker's own TTL)."""
    import connections, signin
    try:
        if not connections.CFG: return
        with S.tx(me) as c:
            if c.execute(MARKED, (tp, signin.TEST_SOURCE, me, MARK)).fetchone() is None: return
        d = connections.first_grant()
        if not d: return
        st, a = connections.call(connections.CFG, "human", tp, "erase:" + tp, "POST", "/api/broker-grants/%s/e2e" % signin.grant_id(tp, d),
                                 json.dumps({"owner": me, "end": True}, separators=(",", ":")).encode(), timeout=connections.SIGNIN_BROKER_S)
        why = a.get("reason") if isinstance(a, dict) else None
        print("test-e2e: asked the broker to end: %d %s" % (st, why if isinstance(why, str) and re.fullmatch(r"[a-z_]{1,40}", why) else ""), flush=True)
    except Exception as e:
        print("test-e2e: the end was not asked (%s)" % type(e).__name__, flush=True)


def due(me):
    """the owner's e2e test people whose marker is TTL old, not erased (read as the owner, who sees what it wrote on them)"""
    import signin
    with S.tx(me) as c:
        return [r[0] for r in c.execute(DUE, {"src": signin.TEST_SOURCE, "me": me, "mark": MARK, "ttl": TTL}).fetchall()]


def sweep_once(me):
    import signin
    n = 0
    for tp in due(me):
        st, _ = signin.erase_test(me, tp, "test-e2e-hour")
        n += st == 200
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
