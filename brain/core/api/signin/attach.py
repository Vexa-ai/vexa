"""A second account at a provider attached to a person already signed in."""

import hashlib
import hmac
import json
import time

from core.api import erase
from core.api.records import keys
from core.api.request import transaction
from core.api.signin import config
from core.api.signin import credentials
from core.api.signin import round_trip
from core.api.signin import sealed_values
from core.api.signin import session
from core.api.signin import step_up

ATTACH_SECONDS = 600         # how long the sealed proof of a sign-in to add stays good after the issuer's answer
FRESH_SECONDS = 600          # approving an add needs the approving person's own sign-in of the last 10 minutes


def k_attach(cfg): return hmac.new(cfg["k_session"], b"attach", hashlib.sha256).digest()   # its own key: never another seal's
def attach_cookie_name(cfg): return "__Host-brain-attach" if cfg["secure"] else "brain-attach"


def attach_back(cfg, h, st, e, hd, mode, sub, k):
    """the issuer's answer for a sign-in to add. Nothing is written: its claims, sealed with their own key for ATTACH_SECONDS, go to
    this browser, which then shows a code (pair_start) for its person to approve where that person is signed in"""
    if not k: return round_trip.refuse(cfg, h, e or "The sign-in was not completed. Please try again.")
    v = sealed_values.seal(k_attach(cfg), {"g": cfg["gen"], "e": e, "hd": hd, "m": mode, "u": sub, "k": k, "x": int(time.time()) + ATTACH_SECONDS})
    to = cfg["origin"] + (st.get("cb") if sealed_values.safe_callback(st.get("cb")) else config.LANDING)
    return h.send(302, raw=b"", ctype="text/plain", headers=session.OWN + [("Location", to), round_trip.cookie(cfg, attach_cookie_name(cfg), v, ATTACH_SECONDS, "Strict"),
                                                                   round_trip.cookie(cfg, cfg["state_cookie"], "", 0, "Lax")])


def attach_proof(cfg, h):
    """the sealed claims attach_back gave this browser, while good, or None"""
    a = sealed_values.unseal(k_attach(cfg), session.cookies(h).get(attach_cookie_name(cfg)) or "")
    if not a or a.get("g") != cfg["gen"] or not isinstance(a.get("x"), int) or a["x"] < time.time() or a.get("m") not in ("a", "c") \
            or not isinstance(a.get("hd"), str) or not all(isinstance(a.get(f), str) and a[f] for f in ("e", "u", "k")): return None
    return {f: a[f] for f in ("e", "hd", "m", "u", "k")}


def attach_start(cfg, hh, add, x):
    """code hh adds sign-in add["k"]: the code's row says so until its end x ({k, m, s: who it is, sealed with k_attach,
    so the row tells a reader nothing). Only this core shows it, to the person approving. -> True when written"""
    adds = {"k": add["k"], "m": add["m"], "s": sealed_values.seal(k_attach(cfg), {"e": add["e"]}), "at": int(time.time())}
    try:
        with transaction.tx(keys.OPERATOR) as c:
            return bool(c.execute("SELECT core_code_adds(%s, %s, to_timestamp(%s))", (hh, json.dumps(adds), x)).fetchone()[0])
    except Exception as e:
        print("signin: attach_start failed (%s)" % type(e).__name__, flush=True)
        return False


def attach_seen(cfg, w, me, d):
    """for a code that adds a sign-in (what its row says it adds, w): {e, k, m} when the approving person me may add it, else {status,
    error}; None for a plain code. Never to the install root; the same kind of sign-in, or an allow-list one to an open person on the
    operator's invite list (kind_ok); the approver's own sign-in of the last FRESH_SECONDS, so a cookie left open or taken cannot give
    a lasting sign-in"""
    if not w: return None
    s = sealed_values.unseal(k_attach(cfg), w.get("s") or "")
    if not s or not isinstance(s.get("e"), str) or w.get("m") not in ("a", "c") or not isinstance(w.get("k"), str): return {"status": 404, "error": "not_found"}
    if me == keys.OPERATOR: return {"status": 403, "error": "attach_operator"}
    if not step_up.kind_ok(d, w["m"]): return {"status": 403, "error": "attach_kind"}
    if int(d.get("x") or 0) - cfg["seconds"] < time.time() - FRESH_SECONDS: return {"status": 403, "error": "fresh_required"}
    return {"e": s["e"], "k": w["k"], "m": w["m"]}


def attach_bind(cfg, add, a):
    """before the code is marked used, sign-in `add` becomes a credential of the approving person (the approval a): that person is neither the
    operator nor erased, of the same kind of sign-in, and the sign-in is still unused, or already this person's (a retry). -> True"""
    d = a.get("d") if isinstance(a.get("d"), dict) else {}
    p = d.get("p")
    if not isinstance(p, str) or p == keys.OPERATOR or erase.erased(p) or not step_up.kind_ok(d, add["m"]): return False
    if credentials.credential_of(add["k"], add["m"]) == p: return True
    return credentials.unused(cfg, add["m"], add["e"], add["u"], add["k"]) and credentials.credential_bind(add["k"], p, add["m"], d.get("k"))


ATTACH_SAY = ("<p data-testid=attach-confirm><strong>This adds a sign-in to you: %s.</strong> From now on it signs in as you, from any browser, "
              "until the operator removes it. Approve only if that sign-in is yours and in front of you now.</p>")
