"""signin_session.py · whether a sign-in session is still live, and sign-out. Every signin global is read as signin.NAME at call time, because the offline checks reassign them."""
import time
import signin


def test_live(s, op):
    """a test person's session: still its owner's own test person, and its owner still signed in"""
    t, n = s.get("t"), s.get("n")
    if not isinstance(t, str) or not isinstance(n, str) or s.get("p") != signin.test_id(op, t, n) or signin.S.erased(t): return False
    with signin.LOCK:
        if s.get("os") in signin.REVOKED: return False                          # its owner signed out: the test session ends with it
    return not (isinstance(s.get("os"), str) and signin.pair_revoked(s["os"]))  # ... on any replica


def mode_live(cfg, s, m, op):
    """the sealed session's mode still admits its person (a: allow-list, c: open, t: made by its owner), through the provider it came by"""
    v = signin.through(cfg, s.get("i"))
    if v is None or (v is not cfg and m != "c"): return False                  # its provider was taken off; an added one gives only open sessions
    if m == "a":
        if not signin.admitted(cfg, s.get("e"), s.get("hd")): return False      # admission narrowed since: the cookie stops working
        if s.get("p") == op: return False                                      # step 72: nobody signs in as the install root
    elif m == "c":
        if not signin.open_person(v, s.get("e"), s.get("hd")) or s.get("p") == op: return False   # open sign-in off since: every open cookie stops
        if not signin.invited(v, s.get("e"), s.get("u")): return False        # "invited": taken off the list since: the cookie stops
    elif m == "t":                                                      # a test person: its id derives from its owner's
        if not test_live(s, op): return False
    else: return False
    if isinstance(s.get("s"), str) and signin.pair_revoked(s["s"]): return False   # signed out on any replica (a signed-out fact)
    return True


def signout(cfg, h):
    lost = False
    for v in (signin.cookies(h).get(cfg["session_cookie"]), signin.cookies(h).get(cfg["owner_cookie"])):   # inside a test account: the owner's too
        s = signin.unseal(cfg["k_session"], v or "")
        if s and isinstance(s.get("s"), str) and isinstance(s.get("x"), int):
            done = signin.pair_revoked(s["s"], here=False)                    # once per session: a replayed cookie writes no second fact
            with signin.LOCK:
                now = time.time()
                for k in [k for k, x in signin.REVOKED.items() if x < now]: del signin.REVOKED[k]
                signin.REVOKED[s["s"]] = s["x"]
            if not done: lost = not signin.pair_signout(s["s"]) or lost        # it, and what it approved with a code, stop on every replica
    if lost: return h.send(503, {"error": "signed out here, but another server, or a browser you approved with a code, may still accept it: sign out again"},
                           headers=signin.OWN + [signin.cookie(cfg, cfg["owner_cookie"], "", 0, "Strict")])   # the session cookie kept: the retry needs it
    return h.send(200, {"url": cfg["origin"] + signin.LANDING}, headers=signin.OWN + [signin.cookie(cfg, cfg["session_cookie"], "", 0, "Strict"),
                                                                        signin.cookie(cfg, cfg["owner_cookie"], "", 0, "Strict")])
