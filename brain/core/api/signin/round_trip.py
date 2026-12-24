"""The way to a provider and back: the state, the claims, and letting the person in."""

import base64
import hashlib
import hmac
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

from core.api import ports
from core.api.records import keys
from core.api.signin import admit
from core.api.signin import attach as signin_attach
from core.api.signin import config
from core.api.signin import credentials
from core.api.signin import new_account
from core.api.signin import own_delete
from core.api.signin import sealed_values
from core.api.signin import session
from core.api.signin import step_up

def own_delete_door(cfg, h, p, q, m):
    """GET /api/auth/delete: this session's own delete, its state. POST /api/auth/delete?confirm=delete: start it. POST
    /api/auth/delete/cancel: cancel it while it is pending (own_delete.py: what may start it, and what then happens)"""
    raw = session.cookies(h).get(cfg["session_cookie"])
    me = session.session_value(cfg, raw)
    if not me: return h.send(401, {"error": "sign in first"}, headers=session.OWN)
    try:
        if m == "GET":
            st, due, quick, _ = own_delete.own_state(me)
            return h.send(200, dict(own_delete.answer(st, due, quick, me), person=me), headers=session.OWN)
        # Bind the confirmation to the original session person. A different
        # tab can replace the cookie between reading the state and posting.
        if "expect" in q and q["expect"] != [me]:
            return h.send(409, {"error": "session changed, reload before confirming"}, headers=session.OWN)
        why = own_delete.may(cfg, sealed_values.unseal(cfg["k_session"], raw or ""), me)
        if why: return h.send(why[0], {"error": why[1]}, headers=session.OWN)
        if p == "/api/auth/delete/cancel": st, a = own_delete.cancel(me)
        elif first(q, "confirm") != "delete": return h.send(400, {"error": "confirm=delete starts it"}, headers=session.OWN)
        else: st, a = own_delete.start(cfg, me, cfg["delete_delay"])
        return h.send(st, a, headers=session.OWN)
    except Exception as e:
        print("own-delete: the door failed (%s)" % type(e).__name__, flush=True)
        return h.send(503, {"error": "the delete could not be recorded; nothing was deleted"}, headers=session.OWN)


def cookie(cfg, name, value, age, same):
    """host-only (__Host- outside loopback), HttpOnly, Path=/, Secure outside loopback. The session is SameSite=Strict (no
    cross-site request carries it, top-level navigations included); the sign-in state is Lax (it must come back on the provider's redirect)"""
    return ("Set-Cookie", "%s=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=%s%s" % (name, value, age, same, "; Secure" if cfg["secure"] else ""))


def first(q, k):
    v = q.get(k) or [None]
    return v[0] if len(v) == 1 else None                                 # a repeated parameter counts as absent


def auth_request(cfg, state, nonce, verifier, prompt=None, max_age=None):
    """the provider's auth door, asked for a code to our callback_path(): its scope, our state and nonce, PKCE S256 of the verifier;
    prompt ("login" for a step-up) and max_age (a step-up: OIDC Core 3.1.2.1, the id token then carries auth_time where the provider
    honours it; not every one does: step_proof) after the nonce when given; the domain hint only with one domain and open sign-in off"""
    p = config.doors(cfg)
    q = {"client_id": cfg["client_id"], "redirect_uri": cfg["origin"] + config.callback_path(p), "response_type": "code",
         "scope": p.scope, "state": state, "nonce": nonce}
    if prompt: q["prompt"] = prompt
    if max_age is not None: q["max_age"] = str(int(max_age))
    q |= {"code_challenge": sealed_values.b64e(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256"}
    if p.domain_hint and len(cfg["hd"]) == 1 and not cfg.get("open"): q[p.domain_hint] = cfg["hd"][0]
    return p.auth_url + "?" + urllib.parse.urlencode(q)


def start(cfg, h, q):
    state, verifier, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(48), secrets.token_urlsafe(16)
    add = {"a": 1} if first(q, "attach") == "1" else {}                     # a sign-in to add, not to sign in with
    if not add and first(q, "elevate") == "1": add = {"el": 1}   # a step-up: the provider is asked to re-authenticate
    if cfg.get("tag"):                                                      # an added provider: its state names it; no sign-in to add, no step-up
        if add.get("a"): return refuse(cfg, h, "This sign-in cannot be added to a person.")
        add = {"i": cfg["tag"]}
    to = auth_request(cfg, state, nonce, verifier, **({"prompt": "login", "max_age": 0} if add.get("el") else {}))
    st = sealed_values.seal(cfg["k_state"], {"g": cfg["gen"], "s": state, "v": verifier, "n": nonce, "cb": sealed_values.safe_callback(first(q, "callbackUrl")), "t": int(time.time())} | add)
    return h.send(302, raw=b"", ctype="text/plain", headers=session.OWN + [("Location", to), cookie(cfg, cfg["state_cookie"], st, session.STATE_SECONDS, "Lax")])


def refuse(cfg, h, why):
    body = ("<!doctype html><meta charset=utf-8><title>Sign-in</title><body style='font-family:system-ui;max-width:26rem;margin:4rem auto'>"
            "<h1>We could not sign you in</h1><p>%s</p><p><a href='%s'>Back</a></p></body>" % (why, config.LANDING))
    return h.send(403, raw=body.encode(), ctype="text/html; charset=utf-8", headers=session.OWN + [cookie(cfg, cfg["state_cookie"], "", 0, "Lax")])


def exchange(cfg, code, verifier):
    """the code for tokens at the provider's token door (no proxy, no redirect followed) -> the token answer, or None"""
    with open(cfg["secret_file"]) as f: secret = f.read().strip()          # read at each exchange: a rotated secret needs no restart
    data = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "client_id": cfg["client_id"], "client_secret": secret,
                                   "code_verifier": verifier, "redirect_uri": cfg["origin"] + config.callback_path(config.doors(cfg))}).encode()
    r = urllib.request.Request(cfg["token_url"], data=data, method="POST", headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
    try:
        with ports.wired().sign_in.open(r, timeout=10) as f:
            if f.status != 200: return None
            d = json.loads(f.read(config.BODY_CAP + 1)[:config.BODY_CAP])
            return d if isinstance(d, dict) else None
    except (urllib.error.URLError, OSError, ValueError): return None


def step_stamp(fresh, mode, person, addr, sub, now):
    """the step-up stamp of a sign-in begun for one (an open person may too): {"el": until}, or {} with the reason logged"""
    may = None if fresh != [True] or mode != "c" else step_up.open_why(person, addr, sub)
    if fresh == [True] and (mode == "a" or (mode == "c" and may is None)): return {"el": now + signin_attach.FRESH_SECONDS}
    step_up.step_refused(fresh, mode, may)
    return {}


def callback(cfg, h, q):
    again = "The sign-in was not completed. Please try again."
    st = sealed_values.unseal(cfg["k_state"], session.cookies(h).get(cfg["state_cookie"]) or "")
    state, code = first(q, "state"), first(q, "code")
    if state_bad(cfg, st, state, code, q) or state_used(st): return refuse(cfg, h, again)
    fresh = step_up.StepState(bool(st.get("el")), st.get("t"))
    person, addr, hd, mode, sub, k = new_account.provider_admit(cfg, code, st.get("v") or "", st.get("n") or "", open_signin=True, attach=bool(st.get("a")), fresh=fresh,
                                                    landing=new_account.landing_name(st.get("cb")))
    if st.get("a"): return signin_attach.attach_back(cfg, h, st, addr, hd, mode, sub, k)   # nothing written for a sign-in to add
    if not person: return refuse(cfg, h, addr or again)
    now = int(time.time()); exp, sid = now + cfg["seconds"], secrets.token_urlsafe(16)
    el = step_stamp(fresh, mode, person, addr, sub, now) if st.get("el") else {}
    sess = sealed_values.seal(cfg["k_session"], dict({"g": cfg["gen"], "p": person, "e": addr, "hd": hd, "m": mode, "x": exp, "s": sid},
                                       **({"u": sub} if mode == "c" else {}), **({"k": k} if k else {}), **el, **({"i": cfg["tag"]} if cfg.get("tag") else {})))
    go = None if cfg.get("tag") else new_account.connect_next(person, sid, addr, hd, mode, sub)   # a waiting Grant first
    return h.send(302, raw=b"", ctype="text/plain", headers=session.OWN + [("Location", go[0] if go else cfg["origin"] + (st.get("cb") if sealed_values.safe_callback(st.get("cb")) else config.LANDING)),
                  cookie(cfg, cfg["session_cookie"], sess, cfg["seconds"], "Strict"), cookie(cfg, cfg["state_cookie"], "", 0, "Lax")] + ([go[1]] if go else []))


def state_bad(cfg, st, state, code, q):
    return (not st or st.get("g") != cfg["gen"] or st.get("i") != cfg.get("tag") or not isinstance(st.get("s"), str) or not state or not code or first(q, "error")
            or not hmac.compare_digest(st["s"], state) or not isinstance(st.get("t"), int) or time.time() - st["t"] > session.STATE_SECONDS)


def state_used(st):
    """True when this state was used already; else marks it used"""
    with session.LOCK:                                                             # one state, one use (this process)
        now = time.time()
        for k in [k for k, t in session.USED.items() if now - t > 900]: del session.USED[k]
        if st["s"] in session.USED: return True
        session.USED[st["s"]] = now
    return False


def id_claims(cfg, code, verifier, nonce):
    """the verified id's claims for this code, or None"""
    tok = exchange(cfg, code, verifier)
    if not tok or not isinstance(tok.get("id_token"), str): return None
    try: c = json.loads(base64.urlsafe_b64decode(tok["id_token"].split(".")[1] + "==="))   # straight from the token door (3.1.3.7)
    except Exception: c = None
    if not isinstance(c, dict) or not isinstance(c.get("nonce"), str) or not hmac.compare_digest(c["nonce"], nonce) \
            or c.get("aud") != cfg["client_id"] or c.get("iss") not in config.doors(cfg).issuers or not isinstance(c.get("exp"), int) or isinstance(c.get("exp"), bool) \
            or c["exp"] < time.time() - 60 or not isinstance(c.get("sub"), str) or not c["sub"] \
            or (cfg.get("tag") and len(c["sub"]) > 255):
        return None
    return c


def admit_person(cfg, c, addr, mode, attach):
    """-> (person, credential key, the person it was bound to) or None"""
    op = keys.OPERATOR
    k = credentials.credential_key(c["iss"], c["sub"])
    iss = config.issuer_of(cfg)                                                 # an added provider's person is its issuer's alone: no record sends it to another
    bound = None if attach or iss else credentials.credential_of(k, mode)             # a sign-in added to a person signs in as that person
    person = bound or (admit.person_of(cfg, addr, c["sub"], op) if mode == "a" else admit.open_id(op, c["sub"], iss))
    if not person or person == op: return None   # nobody signs in as the install root
    person = admit.after_erase(person)                                          # an erased account signs up again as a new, empty one
    if not person: return None
    return person, k, bound


def admit_written(cfg, c, person, addr, hd, mode, k, bound, landing=None):
    new = bool(landing) and new_account.new_person(person)                           # read before its own nodes are written: only a new person keeps a name
    if mode == "c":
        r = new_account.open_nodes(cfg, person, addr, hd)
        if r[0]:
            new_account.profile(person, c, bound)                                    # after admission and the person's own nodes; never refuses
            if not config.issuer_of(cfg): new_account.verified_email(person, c)      # the declared provider's word alone: others act on this address
            if new: new_account.landing_kept(person, landing)                        # the name its first sign-in started from
        return r + (c["sub"], k if bound else None)
    if not new_account.own_nodes(person):                                             # its Person node and its own Group, made by itself, once
        return None, None, None, None, None, None
    new_account.account_nodes(person)                                                 # what a new account gets and its Grant; never refuses.
    new_account.profile(person, c, bound)                                             # the operator's Person is an account like any other
    new_account.verified_email(person, c)                                             # the address the mail broker may trust; never refuses
    if new: new_account.landing_kept(person, landing)                                 # the name its first sign-in started from
    return person, addr, hd, mode, None, k if bound else None
