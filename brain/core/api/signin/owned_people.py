"""A person another person signs in for: made, bound and signed in only by its owner."""

import time

from core.api.records import erase
from core.api.records import keys
from core.api.request import context
from core.api.request import errors
from core.api.signin import above
from core.api.signin import config
from core.api.signin import pair
from core.api.signin import sealed_values
from core.api.signin import session

# An owner's test people are found from the owner's own claim facts (every make claims n on the owner's node first), then those
# people's own facts, both read by node id. A read by fact kind alone would scan every fact under the read policy, which on a large
# brain outlasts the make's own time limit.
CLAIMS_OF = ("SELECT body->>'n', at > now() - interval '2 minutes' FROM fact WHERE node = %(me)s::uuid AND source = %(src)s "
               "AND by = %(me)s::uuid AND body->>'kind' = 'test-account-claim'")


def owner_session(cfg, h):
    """(owner, raw cookie, sealed fields) for a live session of the provider's sign-in (mode a or c), never a test person's (none of them owns test
    people); else (None, None, None)"""
    raw = session.cookies(h).get(cfg["session_cookie"])
    me = session.session_value(cfg, raw)
    d = sealed_values.unseal(cfg["k_session"], raw or "") if me else None
    if not me or not d or d.get("m") not in ("a", "c") or d.get("pp"): return None, None, None   # never a session signed in with a code
    return me, raw, d


# ---- test people for a subagent, from the owner's own credential (POST /v1/test-account..., the MCP tools) ----------------
def owner_cred():
    """(owner, its credential) for this request's caller when it may make test people: a live session of the provider's sign-in, mode a or c
    (("s", the session's sealed fields)) or a connector access token ("c", its claims). Never a test person's credential (no test
    people of test people, no tokens or links from a test token), never a signed bearer (it has no id that can be revoked).
    Anything else: Fail 403"""
    k, d = getattr(context.AGENT, "cred", None) or (None, None)
    if k == "s" and isinstance(d, dict) and d.get("m") in ("a", "c") and not d.get("pp") and isinstance(d.get("s"), str) and isinstance(d.get("x"), int):
        return d["p"], ("s", d)
    if k == "c" and isinstance(d, dict) and d.get("m") is None and isinstance(d.get("gi"), str) and isinstance(d.get("x"), int):
        return d["p"], ("c", d)
    raise errors.Fail(403, "test accounts are made from your own sign-in: your browser session or your connector token (never a test "
                      "account's credential, never a signed bearer)")


def owner_bound(o):
    """the owner credential a test token is sealed with, still live, from its ids alone (no address, hd or subject in a
    token): a session not signed out (on any replica, pair_revoked) and of this release's generation, an open person's only while open
    sign-in is on; a connector token's grant not revoked. The owner not erased, the credential not expired. An owner taken off the
    allow-list or the invite list is not seen here: its test tokens end at their expiry, 1 h at most (auth_tokens.TEST_TOKEN_SECONDS)"""
    if not isinstance(o, dict) or not isinstance(o.get("x"), int) or o["x"] < time.time() or not isinstance(o.get("p"), str) or erase.erased(o["p"]): return False
    if o.get("k") == "s":
        with session.LOCK:
            if o.get("s") in session.REVOKED: return False
        if not isinstance(o.get("s"), str) or pair.pair_revoked(o["s"]): return False
        cfg = config.CFG
        if not cfg or o.get("g") != cfg["gen"]: return False           # a release ends it with every session
        return o.get("m") == "a" or (o.get("m") == "c" and (config.through(cfg, o.get("i")) or {}).get("open") and o["p"] != keys.OPERATOR)
    if o.get("k") == "c":
        return bool(above.auth_tokens.CFG) and isinstance(o.get("gi"), str) and not above.auth_tokens.revoked(o["gi"])
    return False


def owner_seal(kind, d):
    """what a test token keeps of its owner's credential: ids only, enough for owner_bound, never the credential"""
    if kind == "s": return dict({"k": "s", "p": d["p"], "s": d["s"], "g": d["g"], "m": d["m"], "x": d["x"]}, **({"i": d["i"]} if d.get("i") else {}))
    return {"k": "c", "p": d["p"], "gi": d["gi"], "x": d["x"]}
