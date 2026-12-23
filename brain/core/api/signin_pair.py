"""signin_pair.py · taking a pair's record and sealing its session. Every signin global is read as signin.NAME at call time, because the offline checks reassign them."""
import json, secrets, time
import signin


def pair_take(cfg, h, t, gone):
    """-> (the approval, the sign-in it adds) once this code is marked used; None when it answered already (it sent the answer itself)"""
    try:
        nid = signin.pair_id()
        with signin.S.tx(signin.S.seedkeys.OPERATOR) as c:
            if not signin.pair_read(c, nid, "pair-approved", t["h"]): h.send(200, {"status": "pending"}, headers=signin.OWN); return None   # no lock to say no
            c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("pair:" + t["h"],))
            a = signin.pair_read(c, nid, "pair-approved", t["h"])
            if signin.pair_read(c, nid, "pair-used", t["h"]): h.send(200, {"status": "expired"}, headers=signin.OWN + gone); return None
            add = t.get("a") if isinstance(t.get("a"), dict) else None
            if (add or {}).get("k") != a.get("k") or (add and not signin.attach_bind(cfg, add, a)):   # C17: one sign-in, named on both sides
                h.send(200, {"status": "expired"}, headers=signin.OWN + gone); return None
            c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", (nid, json.dumps({"kind": "pair-used", "h": t["h"]})))
    except Exception: h.send(200, {"status": "pending"}, headers=signin.OWN); return None   # busy: the browser polls again in 2 s
    return a, add


def pair_session(cfg, t, a, add):
    """-> (the new browser's session fields, their expiry), or None when it may not sign in"""
    d = a.get("d") if isinstance(a.get("d"), dict) else {}
    x = int(time.time()) + cfg["seconds"] if add else min(int(time.time()) + cfg["seconds"], int(d.get("x") or 0))   # an added sign-in: its own
    if d.get("g") != cfg["gen"] or x <= time.time() or not t["x"] - signin.PAIR_SECONDS <= int(a.get("at") or 0) <= t["x"]: return None
    sid = secrets.token_urlsafe(16)
    sess = (dict({f: add[f] for f in ("e", "hd", "m", "k")}, p=d.get("p"), g=cfg["gen"], x=x, s=sid, **({"u": add["u"]} if add["m"] == "c" else {}))
            if add else dict({k: d[k] for k in ("p", "e", "hd", "m", "u", "k", "i") if k in d}, g=cfg["gen"], x=x, s=sid, pp=1, os=a.get("os")))
    if signin.session_value(cfg, signin.seal(cfg["k_session"], sess)) != d.get("p"): return None   # admission narrowed, or signed out
    return sess, x
