"""A test person's account: the link that opens it once, and the check of who owns it."""

import hashlib
import hmac
import json
import secrets
import time
import urllib.parse
import uuid

from core.api.records import batch
from core.api.records import erase
from core.api.records import keys
from core.api.records import limits
from core.api.records import requests
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.api.signin import above
from core.api.signin import admit
from core.api.signin import config
from core.api.signin import new_account
from core.api.signin import own_delete
from core.api.signin import owned_people
from core.api.signin import round_trip
from core.api.signin import sealed_values
from core.api.signin import session
from core.api.signin import end_to_end_person

# ---- test accounts ----------------------------------------------------------------------------------------------------------
TEST_SECONDS = 3600
TEST_MAKE_WRITES = 9               # the ops one make writes, counted on the owner's write rate (writes_ok)
TEST_SOURCE = "signin"
TEST_ENTER_SECONDS = 120           # a one-time enter link's life
MADE_OF = ("SELECT f.node::text, f.body->>'n', f.at, EXISTS (SELECT 1 FROM fact e WHERE e.node = f.node AND e.source = 'erase') "
             "FROM fact f WHERE f.node = ANY(%(ids)s::uuid[]) AND f.source = %(src)s AND f.by = f.node "
             "AND f.body->>'kind' = 'test-account' AND f.body->>'owner' = %(me)s ORDER BY f.id")


def made_of(c, me):
    """-> (claims [(n, within the last 2 minutes)], made [(person, n, at, erased)]) of the owner `me`, through the cursor c"""
    claims = [(n, bool(fresh)) for n, fresh in c.execute(owned_people.CLAIMS_OF, {"me": me, "src": TEST_SOURCE}).fetchall() if isinstance(n, str)]
    op = keys.OPERATOR
    ids = sorted({test_id(op, me, n) for n, _ in claims})
    made = c.execute(MADE_OF, {"ids": ids, "src": TEST_SOURCE, "me": me}).fetchall() if ids else []
    return claims, [(str(p), n, a, bool(e)) for p, n, a, e in made]


def live_of(c, me):
    """live test people of an owner: each made one not erased, plus each claim of the last 2 minutes whose test person is not made yet"""
    claims, made = made_of(c, me)
    made_n = {n for _, n, _, _ in made}
    return len({n for _, n, _, e in made if not e} | {n for n, fresh in claims if fresh and n not in made_n})


def test_id(operator, owner, n):
    """a test person's id: uuid5 of "test:<owner>:<n>" in the open namespace. The provider's subjects are digits, so no account of it maps
    to such an id, and the switch recomputes it from the owner: nobody enters a person that was not made from their own id"""
    return admit.open_id(operator, "test:%s:%s" % (owner, n))


def test_cookies(cfg, owner, owner_raw, owner_x, person, n, owner_s, sid=None):
    sess = sealed_values.seal(cfg["k_session"], {"g": cfg["gen"], "p": person, "e": "test+%s@test.invalid" % n, "hd": "", "m": "t", "t": owner, "n": n,
                                   "os": owner_s, "x": min(int(time.time()) + TEST_SECONDS, int(owner_x)), "s": sid or secrets.token_urlsafe(16)})
    return [round_trip.cookie(cfg, cfg["session_cookie"], sess, TEST_SECONDS, "Strict"),
            round_trip.cookie(cfg, cfg["owner_cookie"], owner_raw, max(0, int(owner_x - time.time())), "Strict")]


def test_door(cfg, h, p, q):
    """POST /api/auth/test/new: a fresh test person made by the signed-in owner, through the same writes a real sign-up makes
    (new_account.own_nodes, budget_nodes), with a test fact and `change` for its owner; the browser is switched into it.
    POST /api/auth/test/switch?person=<id>: back into a test person this owner made. POST /api/auth/test/back: the owner again.
    POST /api/auth/test/delete?person=<id>: test_delete. /api/auth/test/enter: test_redeem.
    The owner's own session is kept in a second cookie meanwhile; every entry is a fact on the test person."""
    if p == "/api/auth/test/back":
        raw = session.cookies(h).get(cfg["owner_cookie"])
        me = session.session_value(cfg, raw); d = sealed_values.unseal(cfg["k_session"], raw or "") if me else None
        if not me or not d or d.get("m") not in ("a", "c"):              # nothing to go back to: leave the test account anyway (both
            return h.send(401, {"error": "no owner session to go back to: sign in again", "url": cfg["origin"] + config.LANDING},   # cookies
                          headers=session.OWN + [round_trip.cookie(cfg, cfg["session_cookie"], "", 0, "Strict"), round_trip.cookie(cfg, cfg["owner_cookie"], "", 0, "Strict")])   # dropped), never stuck inside
        return h.send(200, {"person": me, "url": cfg["origin"] + config.LANDING}, headers=session.OWN + [
            round_trip.cookie(cfg, cfg["session_cookie"], raw, max(0, int(d["x"] - time.time())), "Strict"), round_trip.cookie(cfg, cfg["owner_cookie"], "", 0, "Strict")])
    if p == "/api/auth/test/enter": return test_redeem(cfg, h, q)
    me, raw, d = owned_people.owner_session(cfg, h)
    if not me: return h.send(401, {"error": "sign in as yourself first: test accounts are made and entered from your own session"}, headers=session.OWN)
    if p == "/api/auth/test/new":
        st, tp, n = test_make(cfg, me, {"kind": "test-account-entered", "by": me, "made": True})
        if st != 201: return h.send(st, {"error": tp}, headers=session.OWN)
        name = round_trip.first(q, "landing")
        if name: new_account.landing_kept(tp, name, door=True)                                 # as a new person's first sign-in keeps its name
        sid = secrets.token_urlsafe(16)                                  # the test person's session, the broker asked within it
        if end_to_end_person.qualifies(cfg, me, d): end_to_end_person.start(me, tp, n, sid)   # the operator's press only: its end-to-end account (end_to_end_person.py)
        return h.send(201, {"person": tp, "url": cfg["origin"] + config.LANDING}, headers=session.OWN + test_cookies(cfg, me, raw, d["x"], tp, n, d["s"], sid))
    if p == "/api/auth/test/switch":
        tp = round_trip.first(q, "person")
        try: tp = str(uuid.UUID(tp or ""))
        except ValueError: return h.send(400, {"error": "person: a test account's id"}, headers=session.OWN)
        n = test_of(me, tp)
        if not n: return h.send(404, {"error": "no test account of yours with this id"}, headers=session.OWN)
        try: batch.write(me, [{"op": "fact", "node": tp, "body": {"kind": "test-account-entered", "by": me}, "source": TEST_SOURCE}])
        except errors.Fail: return h.send(503, {"error": "the entry could not be recorded"}, headers=session.OWN)
        new_account.account_nodes(tp, grant=False)   # as at every sign-in: what a new account gets, the keys still missing
        return h.send(200, {"person": tp, "url": cfg["origin"] + config.LANDING}, headers=session.OWN + test_cookies(cfg, me, raw, d["x"], tp, n, d["s"]))
    if p == "/api/auth/test/delete": return test_delete(h, me, round_trip.first(q, "person"))
    return h.send(404, {"error": "no such path"}, headers=session.OWN)


def test_delete(h, me, tp):
    """POST /api/auth/test/delete?person=<id>: one press from the owner's own session erases ONE test person that owner made, through the
    same core_erase_self a person's signed erase runs, as that test person. Only a live test person of this owner (test_of: its id
    recomputes from the owner and its n); a real person, the operator, someone else's test person or an erased one is 404. The erase
    receipt (source erase) stops the test person's cookies and tokens at once and frees its place under the Limits record's made_people.
    The act hash names the owner, the test person and the door; the owner's own node keeps a fact of it, because the test person's own
    facts go with the erase. Never a real account's erase: a person signs that one themself (records/signed.py, erase)."""
    try: tp = str(uuid.UUID(tp or ""))
    except ValueError: return h.send(400, {"error": "person: a test account's id"}, headers=session.OWN)
    st, a = erase_test(me, tp, "test-delete")
    return h.send(st, a, headers=session.OWN)


def erase_test(me, tp, door):
    """erases the test person tp that its owner `me` made: for the delete button (test_delete) and for the hourly sweep
    (end_to_end_person.sweep_once, door test-e2e-hour) -> (status, answer). An end-to-end test person's outside account is ended first
    (end_to_end_person.end), best effort: the hour ends it anyway. The owner's fact of the delete is written once the erase has returned;
    when that write fails the delete still stands, and the act and its hash go to the log instead"""
    if not test_of(me, tp): return 404, {"error": "no test account of yours with this id"}
    act = json.dumps({"v": 1, "act": "erase", "who": tp, "by": me, "door": door, "at": int(time.time())}, sort_keys=True, separators=(",", ":"))
    ah = hashlib.sha256(act.encode()).hexdigest()
    end_to_end_person.end(me, tp)   # asked as the test person, so before the erase ends its credentials
    try:
        above.hooks.erase_hooks(tp)   # as in a signed erase: no hook outlives its maker
        above.hooks.erase_connections(tp)                              # nor a connection its holder
        with transaction.tx(tp) as c: r = c.execute("SELECT core_erase_self(%s)", (ah,)).fetchone()[0]
    except Exception: return 503, {"error": "the test account could not be deleted"}
    # written once the erase has returned, so a failed erase leaves no fact saying deleted; the erase receipt stands either way
    try: batch.write(me, [{"op": "fact", "node": me, "body": {"kind": "test-account-deleted", "person": tp, "hash": ah}, "source": TEST_SOURCE}])
    except errors.Fail: print("test accounts: a delete was done but not recorded on its owner: act %s, hash %s" % (act, ah), flush=True)   # ids only
    return 200, {"person": tp, "deleted": True, "receipt": r}


def start_sweep():
    """starts the sweeps, once config.CFG is set: the hourly one of end-to-end test people, when this deployment names their owner, and,
    while sign-in is on, the one of own deletes that are due (own_delete.py)"""
    if config.CFG: own_delete.sweeper(config.CFG)
    return end_to_end_person.sweeper(config.CFG)


def test_make(cfg, me, made, rid=None, sent=None):
    """a fresh test person of the owner `me`, through the same writes a real sign-up makes (new_account.own_nodes, budget_nodes), with its
    test fact, `change` for its owner, and `made` (a fact the owner writes on it: how it was made). The cap (made_people live, from the
    Limits record, counted and claimed in one transaction under a per-owner lock, so parallel makes cannot pass it) and the owner's write
    rate are checked here for every door that makes one: the cookie door, POST /v1/test-account and the MCP tool. Both follow the
    operator's limits flag, as open sign-in's do: in count mode (cfg count_only, the default) the Limits record is not read, every make is
    claimed and counted the same, and neither refuses; in limit mode both refuse.
    -> (201, person, n), or (status, why, None)"""
    op, n = keys.OPERATOR, secrets.token_hex(8)
    cnt, most = cfg["count_only"], None                                 # count mode: no cap (the operator's flag switches it on)
    if not cnt:
        try: most = limits.get("made_people")                        # the operator's Limits record; missing or invalid: refused
        except (limits.Missing, errors.Fail) as e: return 503, "refused while the operator's limits are unreadable (%s)" % e, None
    rate, taken, at = True, False, time.time()
    try:      # count and claim in one transaction, under a per-owner lock
        with transaction.tx(me) as c:                                             # the owner sees every test person it made (it holds change)
            c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("test-new:" + me,))
            live = live_of(c, me)
            # under the cap, the write rate next, so a make refused for it holds no claim
            if most is None or live < most: rate = taken = admit.writes_ok(cfg, me, TEST_MAKE_WRITES, count=cnt, at=at)
            if (most is None or live < most) and rate:   # the claim: a fact on the owner's own node, counted until its test person is made (or 2 minutes)
                c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)",
                          (me, json.dumps({"kind": "test-account-claim", "n": n}), TEST_SOURCE))
    except Exception:
        if taken: admit.writes_back(me, TEST_MAKE_WRITES, at)   # nothing was claimed: the writes counted for it are given back
        return 503, "busy, retry", None
    if most is not None and live >= most: return 429, "at most %d test accounts at once: delete one first" % most, None
    if not rate: return 429, "too many test accounts made this minute", None
    tp = test_id(op, me, n)
    if not new_account.own_nodes(tp) or not new_account.budget_nodes(cfg, tp): return 503, "the test account could not be made", None
    new_account.account_nodes(tp, grant=False)   # what a new account gets, as at a sign-up; no Grant
    try:
        batch.write(tp, [{"op": "fact", "node": tp, "body": {"kind": "test-account", "test": True, "owner": me, "n": n}, "source": TEST_SOURCE},
                     {"op": "link", "src": me, "dst": tp, "kind": "change"}])
        batch.write(me, [{"op": "fact", "node": tp, "body": made, "source": TEST_SOURCE}], rid=rid, sent=sent)   # the receipt names the person
    except errors.Fail: return 503, "the test account could not be made", None
    return 201, tp, n


def test_fact(reader, tp):
    """the first fact the person tp wrote on itself with this module's source, read as `reader`: its test-account fact, if tp is one"""
    try:
        with transaction.tx(reader) as c:
            r = c.execute("SELECT body FROM fact WHERE node = %s AND source = %s AND by = %s ORDER BY id LIMIT 1", (tp, TEST_SOURCE, tp)).fetchone()
    except Exception: return None
    b = r[0] if r else None
    b = json.loads(b) if isinstance(b, str) else b
    return b if isinstance(b, dict) and b.get("kind") == "test-account" and isinstance(b.get("owner"), str) and isinstance(b.get("n"), str) else None


def test_of(me, tp):
    """n of the live test person tp when `me` made it, else None. Its id recomputes from the owner (test_id): a test-account fact
    copied onto anyone else names no one"""
    b = test_fact(me, tp)
    if not b or b["owner"] != me or tp != test_id(keys.OPERATOR, me, b["n"]) or erase.erased(tp): return None
    return b["n"]


def test_list(me):
    """the owner's live test people, oldest first: [{person, n, at}]"""
    with transaction.tx(me) as c:
        _, made = made_of(c, me)
    rows = [(p, n, a) for p, n, a, e in made if not e]
    op = keys.OPERATOR
    return [{"person": str(p), "n": n, "at": a.isoformat() if hasattr(a, "isoformat") else a} for p, n, a in rows
            if isinstance(n, str) and str(p) == test_id(op, me, n) and not erase.erased(str(p))]


def test_new(args, rid=None):
    """POST /v1/test-account and the MCP tool test_account_new: a fresh test person (the cookie door's cap, rate and id) and a test
    token for it; with args.person, a fresh token for one of the caller's own live test people instead (no person made). The
    token is sealed with the owner's credential and ends with it (mcp/auth_tokens.py, test_token)"""
    me, (kind, d) = owned_people.owner_cred()
    cfg = config.CFG
    if not cfg or not above.auth_tokens.CFG: raise errors.Fail(503, "test accounts need sign-in")
    rid, _, sent = requests.request(rid, False, args)   # a resend under its id names the person it made
    k = None
    if rid:
        with transaction.tx(me) as c: k = requests.replayed(c, rid, sent)
    tp = k[0]["node"] if k else args.get("person")
    if tp is not None:
        try: tp = str(uuid.UUID(tp))
        except (ValueError, TypeError, AttributeError) as exc: raise errors.Fail(400, "person: a test account's id") from exc
        n = test_of(me, tp)
        if not n: raise errors.Fail(404, "no test account of yours with this id")
        if end_to_end_person.marked(me, tp): raise errors.Fail(403, "this test account is its owner's end-to-end one: only the owner's own browser enters it")
        made = False
    else:
        # the make's writes are this module's own fixed ones (the operator's budget limit among them), the same as the cookie door's:
        # outside the caller's agent claim and open mark, which are put back at once
        saved = (context.AGENT.v, context.AGENT.limited, getattr(context.AGENT, "rid", None))
        context.AGENT.v = context.AGENT.limited = context.AGENT.rid = None                  # the make's own writes take no id: only its last one, below
        try: st, tp, n = test_make(cfg, me, {"kind": "test-account-token", "by": me, "made": True}, rid, sent)
        finally: context.AGENT.v, context.AGENT.limited, context.AGENT.rid = saved
        if st != 201: raise errors.Fail(st, tp)
        made = True
    tok, x = above.auth_tokens.test_token(above.auth_tokens.CFG, tp, me, n, owned_people.owner_seal(kind, d))
    if not made:
        try: batch.write(me, [{"op": "fact", "node": tp, "body": {"kind": "test-account-token", "by": me}, "source": TEST_SOURCE}], rid=rid, sent=sent)
        except errors.Fail as exc: raise errors.Fail(503, "the token could not be recorded") from exc
    return dict({"person": tp, "token": tok, "expires": x}, **({"replayed": True} if k else {}))


def test_accounts():
    """GET /v1/test-accounts and the MCP tool test_accounts: the caller's own live test people (from its own credential)"""
    me, _ = owned_people.owner_cred()
    return {"accounts": test_list(me)}


def k_enter(cfg): return hmac.new(cfg["k_session"], b"test-enter", hashlib.sha256).digest()   # its own key: never a session's seal


def test_enter(person, rid=None):
    """POST /v1/test-account/<id>/enter and the MCP tool test_account_enter: a one-time link on this site that puts a browser
    already signed in as this owner inside its test person (test_redeem). TEST_ENTER_SECONDS, one use, never past the owner's
    credential"""
    me, (kind, d) = owned_people.owner_cred()
    requests.request(rid, False, None)                                         # the id is checked; nothing is written here, so nothing is kept
    cfg = config.CFG
    if not cfg: raise errors.Fail(503, "test accounts need sign-in")
    try: tp = str(uuid.UUID(person))
    except (ValueError, TypeError, AttributeError) as exc: raise errors.Fail(400, "person: a test account's id") from exc
    n = test_of(me, tp)
    if not n: raise errors.Fail(404, "no test account of yours with this id")
    if end_to_end_person.marked(me, tp): raise errors.Fail(403, "this test account is its owner's end-to-end one: only the owner's own browser enters it")
    x = min(int(time.time()) + TEST_ENTER_SECONDS, d["x"])
    t = sealed_values.seal(k_enter(cfg), {"g": cfg["gen"], "o": me, "p": tp, "n": n, "x": x, "j": secrets.token_urlsafe(16)})
    return {"person": tp, "url": cfg["origin"] + "/api/auth/test/enter?" + urllib.parse.urlencode({"t": t}), "expires": x}


def test_redeem(cfg, h, q):
    """/api/auth/test/enter?t=<link>: GET answers this site's page with one press (a POST of the same link from this site, so the
    browser's Strict session goes with it whatever page the link was opened from); POST (this site's Origin: answer() checked it)
    redeems it, once: only in a browser signed in as the link's owner (its session, or the owner session it stashed while inside a
    test account), it sets the test session exactly as /api/auth/test/switch does and lands on the panel. Not this owner: 403;
    used or expired: 410; not a link of ours: 403"""
    t = redeem_link(cfg, q)
    if not t:
        return h.send(403, {"error": "not an enter link of this site"}, headers=session.OWN)
    gone = lambda: h.send(410, {"error": "this enter link was used or has expired: ask for a new one"}, headers=session.OWN)
    if t["x"] < time.time(): return gone()
    if h.command == "GET":
        if test_used(t): return gone()
        body = ("<!doctype html><meta charset=utf-8><title>Test account</title><body style='font-family:system-ui;max-width:26rem;margin:4rem auto'>"
                "<h1>Test account</h1><form method=post><button type=submit>Enter</button></form><p><a href='%s'>Back</a></p></body>" % config.LANDING)
        return h.send(200, raw=body.encode(), ctype="text/html; charset=utf-8", headers=session.OWN)
    me, raw, d = redeem_owner(cfg, h)
    if not me or me != t["o"]: return h.send(403, {"error": "open this link in a browser signed in as the account that asked for it"}, headers=session.OWN)
    if test_of(me, t["p"]) != t["n"]: return h.send(404, {"error": "no test account of yours with this id"}, headers=session.OWN)
    if end_to_end_person.marked(me, t["p"]): return h.send(403, {"error": "this test account is its owner's end-to-end one: only the owner's own browser enters it"}, headers=session.OWN)
    try: used = redeem_use(me, t)
    except Exception: return h.send(503, {"error": "busy, retry"}, headers=session.OWN)
    if used: return gone()
    new_account.account_nodes(t["p"], grant=False)   # as at every sign-in: what a new account gets, the keys still missing
    return h.send(303, raw=b"", ctype="text/plain", headers=session.OWN + [("Location", cfg["origin"] + config.LANDING)] + test_cookies(cfg, me, raw, d["x"], t["p"], t["n"], d["s"]))


USED_SQL = "SELECT 1 FROM fact WHERE node = %s AND source = %s AND body->>'kind' = 'test-account-entered' AND body->>'j' = %s"


def test_used(t):
    """the link was redeemed already (read as its owner, who sees the entry facts on its test person)"""
    try:
        with transaction.tx(t["o"]) as c: return c.execute(USED_SQL, (t["p"], TEST_SOURCE, t["j"])).fetchone() is not None
    except Exception: return False


def redeem_link(cfg, q):
    """the enter link's fields, or None when it is not one of this site's"""
    v = round_trip.first(q, "t")
    t = sealed_values.unseal(k_enter(cfg), v) if isinstance(v, str) and 0 < len(v) <= 2048 else None
    if not t or t.get("g") != cfg["gen"] or not all(isinstance(t.get(k), str) for k in ("o", "p", "n", "j")) or not isinstance(t.get("x"), int): return None
    return t


def redeem_owner(cfg, h):
    me, raw, d = owned_people.owner_session(cfg, h)
    if not me:                                                           # inside a test account: the owner's stashed session
        raw = session.cookies(h).get(cfg["owner_cookie"])
        me = session.session_value(cfg, raw); d = sealed_values.unseal(cfg["k_session"], raw or "") if me else None
        if not d or d.get("m") not in ("a", "c"): me = None
    return me, raw, d


def redeem_use(me, t):
    """one use across replicas: the entry fact names the link, checked and written in one transaction under the link's lock -> used?"""
    with transaction.tx(me) as c:
        c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("test-enter:" + t["j"],))
        if c.execute(USED_SQL, (t["p"], TEST_SOURCE, t["j"])).fetchone(): return True
        c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)",
                  (t["p"], json.dumps({"kind": "test-account-entered", "by": me, "j": t["j"]}), TEST_SOURCE))
    return False
