"""A sign-in link: printed by the operator's own command on the machine the brain runs on, short-lived, used once.

    python -m core.api.signin.link <address>      run where brain-api runs (its environment): prints the link, valid LINK_SECONDS

It serves an install with no sign-in provider: it is on only with BRAIN_SIGNIN_LINK=1 and no provider set (config.configure refuses
both). No request on the network makes a link: whoever can run this command already holds the session key it is sealed with.
The link is sealed under a key of its own, derived from the session key, so it is never a session, a state or a test person's link.
Opening it (GET) shows one button; its POST from this site redeems it once, on any replica: the use is a fact on the person, checked
and written in one transaction under the link's lock. The person is the address's own (link_person), signed in as an allow-list
person; the address counts as given by the operator, never as verified by a provider.
"""

import hashlib
import hmac
import json
import re
import secrets
import sys
import time
import urllib.parse
import uuid

from core.api.request import transaction
from core.api.signin import admit
from core.api.signin import config
from core.api.signin import new_account
from core.api.signin import round_trip
from core.api.signin import sealed_values
from core.api.signin import session

LINK_SECONDS = 600
PATH = "/api/auth/link"
SOURCE = "signin"
USED = "SELECT 1 FROM fact WHERE node = %s AND source = %s AND body->>'kind' = 'signin-link-used' AND body->>'j' = %s"


def k_link(cfg): return hmac.new(cfg["k_session"], b"signin-link/v1", hashlib.sha256).digest()


def link_person(operator, addr):
    """the person an address signs in as by link: uuid5 of "<operator>:link:<address>", so no provider's subject maps to it"""
    return str(uuid.uuid5(config.PERSON_NS, "%s:link:%s" % (operator, addr.lower())))


def make(cfg, addr, now=None):
    """-> (the link, its expiry). Refused (ValueError) for anything but one plain address, or when sign-in by link is off"""
    if not cfg or not cfg.get("link"): raise ValueError("sign-in by link is off (BRAIN_SIGNIN_LINK=1, and no sign-in provider)")
    a = (addr or "").strip().lower()
    if len(a) > 254 or not admit.ADDRESS.match(a): raise ValueError("not one address: %r" % addr)
    x = int(now if now is not None else time.time()) + LINK_SECONDS
    t = sealed_values.seal(k_link(cfg), {"g": cfg["gen"], "e": a, "x": x, "j": secrets.token_urlsafe(16)})
    return cfg["origin"] + PATH + "?" + urllib.parse.urlencode({"t": t}), x


def read(cfg, q):
    """the link's fields, or None when it is not one of this site's"""
    v = round_trip.first(q, "t")
    t = sealed_values.unseal(k_link(cfg), v) if isinstance(v, str) and 0 < len(v) <= 2048 else None
    if not t or t.get("g") != cfg["gen"] or not isinstance(t.get("e"), str) or not admit.ADDRESS.match(t["e"]) \
            or not isinstance(t.get("j"), str) or not isinstance(t.get("x"), int) or isinstance(t.get("x"), bool):
        return None
    return t


PAGE = ("<!doctype html><meta charset=utf-8><title>Sign in</title><body style='font-family:system-ui;max-width:26rem;margin:4rem auto'>"
        "<h1>Sign in</h1><p>as %s</p><form method=post><button type=submit>Sign in</button></form></body>")


def headers():
    """the headers of every answer at the link's path: kept by no cache, since its link carries a credential until it is used"""
    return session.OWN + [("Cache-Control", "no-store")]


def redeem(cfg, h, q):
    """GET: this site's page with one press, so a link opened by a preview or a mail scanner is not used. POST (this site's Origin,
    checked by session.answer): signs the browser in as the link's person, once. Used or expired: 410; not a link of ours: 403"""
    t = read(cfg, q)
    if not t: return h.send(403, {"error": "not a sign-in link of this site"}, headers=headers())
    gone = lambda: h.send(410, {"error": "this sign-in link was used or has expired: ask the operator for a new one"}, headers=headers())
    if t["x"] < time.time(): return gone()
    op = admit.records_keys.OPERATOR
    person = link_person(op, t["e"])
    if person == op: return h.send(403, {"error": "not a sign-in link of this site"}, headers=headers())
    if h.command == "GET":
        if used(person, t): return gone()
        body = PAGE % re.sub(r"[^A-Za-z0-9@._+-]", "", t["e"])
        # Referrer-Policy same-origin, not OWN's no-referrer: under no-referrer a browser sends "Origin: null" on this form's own
        # post, and same_site_write refuses it. The link still goes to no other site
        return h.send(200, raw=body.encode(), ctype="text/html; charset=utf-8",
                      headers=[(k, "same-origin" if k == "Referrer-Policy" else v) for k, v in headers()])
    if admit.after_erase(person) != person:                              # its account was deleted: a link never opens another one
        return h.send(403, {"error": "the account of this address was deleted; it does not sign in by link again"}, headers=headers())
    new = new_account.new_person(person)
    if not new_account.own_nodes(person): return h.send(503, {"error": "busy, retry"}, headers=headers())
    try: taken = use(person, t)
    except Exception: return h.send(503, {"error": "busy, retry"}, headers=headers())
    if taken: return gone()
    new_account.account_nodes(person)                                    # what a new account gets; never refuses
    if new: new_account.profile(person, {"name": t["e"]})
    now = int(time.time())
    sess = sealed_values.seal(cfg["k_session"], {"g": cfg["gen"], "p": person, "e": t["e"], "hd": "", "m": "a", "lk": 1,
                                                 "x": now + cfg["seconds"], "s": secrets.token_urlsafe(16)})
    print(json.dumps({"signin": "link", "person": person}), flush=True)   # never the link itself: it is a credential until used
    return h.send(303, raw=b"", ctype="text/plain", headers=headers() + [("Location", cfg["origin"] + config.LANDING),
                  round_trip.cookie(cfg, cfg["session_cookie"], sess, cfg["seconds"], "Strict")])


def used(person, t):
    try:
        with transaction.tx(person) as c: return c.execute(USED, (person, SOURCE, t["j"])).fetchone() is not None
    except Exception: return False


def use(person, t):
    """one use across replicas: checked and written in one transaction under the link's lock -> True when it was used before"""
    with transaction.tx(person) as c:
        c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("signin-link:" + t["j"],))
        if c.execute(USED, (person, SOURCE, t["j"])).fetchone(): return True
        c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)",
                  (person, json.dumps({"kind": "signin-link-used", "j": t["j"]}), SOURCE))
    return False


def live(cfg, s, op):
    """a session a link opened: live while sign-in by link is on, for exactly the person its address names"""
    return bool(cfg.get("link")) and isinstance(s.get("e"), str) and s.get("p") != op and s.get("p") == link_person(op, s["e"])


def main(argv):
    if len(argv) != 2 or argv[1].startswith("-"): sys.exit("usage: python -m core.api.signin.link <address>")
    try: url, x = make(config.configure(), argv[1])
    except ValueError as e: sys.exit("refused: %s" % e)
    print(url)
    print("valid until %s UTC, once" % time.strftime("%H:%M", time.gmtime(x)), file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv)
