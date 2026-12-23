"""signin_redeem.py · the one-time enter link and the owner check behind it. Every signin global is read as signin.NAME at call time, because the offline checks reassign them."""
import json
import signin


def redeem_link(cfg, q):
    """the enter link's fields, or None when it is not one of this site's"""
    v = signin.first(q, "t")
    t = signin.unseal(signin.k_enter(cfg), v) if isinstance(v, str) and 0 < len(v) <= 2048 else None
    if not t or t.get("g") != cfg["gen"] or not all(isinstance(t.get(k), str) for k in ("o", "p", "n", "j")) or not isinstance(t.get("x"), int): return None
    return t


def redeem_owner(cfg, h):
    me, raw, d = signin.owner_session(cfg, h)
    if not me:                                                           # inside a test account: the owner's stashed session
        raw = signin.cookies(h).get(cfg["owner_cookie"])
        me = signin.session_value(cfg, raw); d = signin.unseal(cfg["k_session"], raw or "") if me else None
        if not d or d.get("m") not in ("a", "c"): me = None
    return me, raw, d


def redeem_use(me, t):
    """one use across replicas: the entry fact names the link, checked and written in one transaction under the link's lock -> used?"""
    with signin.S.tx(me) as c:
        c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("test-enter:" + t["j"],))
        if c.execute(signin.USED_SQL, (t["p"], signin.TEST_SOURCE, t["j"])).fetchone(): return True
        c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)",
                  (t["p"], json.dumps({"kind": "test-account-entered", "by": me, "j": t["j"]}), signin.TEST_SOURCE))
    return False
