"""What a person signs with a key of their own: checked, and done as them.

No access rule lives here: every write is plain SQL (or a core function) run as the caller, and the core's checks decide.

sign       A person's press: {content, signer, sig}. `content` is the exact text signed (JSON: {"v":1,"act":"batch"|"erase",
           ..., "nonce", "exp"}); `sig` is Ed25519 over its UTF-8 bytes with the PERSON's key (never the session token's key).
           The core runs the act with the signer as caller, in one transaction with a record fact on the signer's node
           (source `sign`: {op: signed-act, hash, act, result}). A repeat of the same content is refused.
join       {"act":"join","person","group"} with presses [{signer, sig}], one or two over the same text: core_join lands the
           member link when the presses hold change on both ends.
erase      A signed act {"act":"erase","who":<signer>}: core_erase_self runs as the signer.

The person-key registry is a directory of <uuid>.pub (PEM) files, PERSON_KEYS (default: persons/, next to the API's public key).
"""

import base64
import hashlib
import json
import os
import psycopg
import time

from core.api.records import needs_above
from core.api.records import batch
from core.api.records import requests
from core.api.request import caller_tokens
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.api.signin import session as signin_session

ACTS = ("batch", "erase", "join")
EXP_MOST = 90 * 86400   # a signed content lives at most this long, as the longest session (sql core_session_longest)
# the signed content of each act (every one also carries v: 1, act, nonce, exp); sealed with the contract (shared/contracts/api.v1)
ACT_FIELDS = {"batch": ("ops",), "erase": ("who",), "join": ("person", "group")}


def person_keys_dir():
    return os.environ.get("BRAIN_PERSON_KEYS") or os.path.join(os.path.dirname(os.environ.get("BRAIN_PUBKEY", ".")), "persons")


# ---- sign -----------------------------------------------------------------------------------------------------------------
def b64d(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def verify_press(a):
    """-> (signer, parsed content, hash). Refuses anything but a valid signature by a registered person over the exact text."""
    from cryptography.hazmat.primitives import serialization as SER
    content, sig, sq = a.get("content"), a.get("sig"), a.get("sig_pq")
    signer = transaction.U(a.get("signer"), "signer")
    if not isinstance(content, str) or not isinstance(sig, str):
        raise errors.Fail(403, "an act runs only on a person's signature: content (the exact text) and sig are required")
    base = os.path.join(person_keys_dir(), signer)
    mode = caller_tokens.MODE
    # v2 (both signatures) is asked when the mode needs it or the person has an ML-DSA key (no downgrade); a sig_pq sent picks it too
    v2 = mode == "require" or (mode == "accept" and os.path.exists(base + ".mldsa65.pub")) or sq is not None
    try:
        if v2 and mode == "off": raise ValueError
        with open(base + ".pub", "rb") as f: pub = SER.load_pem_public_key(f.read())
        pub.verify(b64d(sig), content.encode())
        if v2:
            with open(base + ".mldsa65.pub", "rb") as f: pq = SER.load_pem_public_key(f.read())
            pq.verify(b64d(sq), content.encode(), caller_tokens.PRESS_CTX)
    except Exception as exc:
        raise errors.Fail(403, "no valid signature by this person over this content") from exc
    try: d = json.loads(content)
    except ValueError as exc: raise errors.Fail(400, "content is not JSON") from exc
    if not isinstance(d, dict) or d.get("v") != (2 if v2 else 1) or d.get("act") not in ACTS: raise errors.Fail(400, "content needs v: %d and act: batch, erase or join" % (2 if v2 else 1))
    if not isinstance(d.get("exp"), int) or d["exp"] < time.time(): raise errors.Fail(403, "the signed content has expired (exp)")
    if d["exp"] > time.time() + EXP_MOST: raise errors.Fail(400, "exp is at most 90 days ahead")
    if not d.get("nonce"): raise errors.Fail(400, "the signed content carries a nonce")
    return signer, d, hashlib.sha256(content.encode()).hexdigest()


SEEN = "SELECT 1 FROM fact WHERE node = %s AND source = 'sign' AND body @> %s::jsonb"
JOIN_EXP_MAX_S = 86400   # a join press is not kept for later: someone taken out of a group must not come back with an old one


def sign(caller, a, rid=None, dry=False):
    if isinstance(a.get("presses"), list): return join(a, rid, dry)
    signer, d, h = verify_press(a)
    if d["act"] == "erase": return erase_signed(signer, d, h, rid, dry)
    if d["act"] == "join": return join(dict(presses=[{"signer": signer, "sig": a.get("sig"), "sig_pq": a.get("sig_pq")}], content=a.get("content")), rid, dry)
    ops = d.get("ops")
    if not isinstance(ops, list) or not ops: raise errors.Fail(400, "a signed batch needs ops: a non-empty list")

    def pre(c):
        c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (h,))
        if c.execute(SEEN, (signer, json.dumps({"op": "signed-act", "hash": h}))).fetchone():
            raise errors.Fail(409, "this signed content already ran", hash=h, reason="refused")
    def post(c, out):  # the record is written by the core from typed values (core_sign_record), never from a caller's body
        return {"node": signer, "id": c.execute("SELECT core_sign_record(%s, 'batch', %s, %s)", (h, len(ops), caller)).fetchone()[0]}
    res = batch.write(signer, list(ops), pre=pre, post=post, rid=rid, dry=dry)
    marks = {k: True for k in ("replayed", "dry_run") if isinstance(res[-1], dict) and res[-1].get(k)}  # as write() marked its answers
    return dict({"signer": signer, "hash": h, "results": res[:-1], "record": res[-1]}, **marks)


def erase_signed(signer, d, h, rid=None, dry=False):
    if d.get("who") != signer: raise errors.Fail(403, "a person erases only themselves (who must be the signer); any other erase is OPEN")
    def run():
        try: return requests.once(signer, lambda c: {"signer": signer, "hash": h, "receipt": c.execute("SELECT core_erase_self(%s)", (h,)).fetchone()[0]}, rid, dry, h)
        except psycopg.Error as e: raise errors.db_fail(e, signer) from e
    if dry or getattr(context.AGENT, "dry", False): return run()
    return needs_above.hooks.erase_stopped(signer, run, h)   # stopped first; then no group webhook outlives its group or its maker, nor a connection its holder


def join(a, rid=None, dry=False):
    """the two-press join: content {"v":1,"act":"join","person","group",nonce,exp}, presses [{signer, sig}] (one or two), all over
    the same exact text. core_join lands the member link when the presses hold change on both ends."""
    ps = a.get("presses") or []
    if not 1 <= len(ps) <= 2 or not all(isinstance(p, dict) for p in ps): raise errors.Fail(400, "presses: one or two {signer, sig}")
    got = [verify_press({"content": a.get("content"), "signer": p.get("signer"), "sig": p.get("sig"), "sig_pq": p.get("sig_pq")}) for p in ps]
    d, h = got[0][1], got[0][2]
    if d["act"] != "join": raise errors.Fail(400, "presses go with act: join")
    person, grp = transaction.U(d.get("person"), "person"), transaction.U(d.get("group"), "group")
    if d["exp"] > time.time() + JOIN_EXP_MAX_S: raise errors.Fail(400, "a join press holds for a day at most (exp)")
    sa = got[0][0]; sb = got[-1][0]
    def run(c):
        if not (dry or getattr(context.AGENT, "dry", False)):          # the same presses join once: a member taken out stays out
            fresh = signin_session.use("join", h, d["exp"])
            if not fresh: raise errors.Fail(409 if fresh is False else 503, "these presses joined already" if fresh is False else "busy, try again")
        c.execute("SELECT core_kind_locks(%s::smallint[], NULL)", ([1, 5],))  # first, the member link's and the loan's (its end re-checks filing)
        c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (h,))   # a press runs once, as sign()'s pre() holds it
        if c.execute(SEEN, (sa, json.dumps({"op": "signed-act", "hash": h}))).fetchone():
            raise errors.Fail(409, "this signed content already ran", hash=h, reason="refused")
        c.execute("SELECT core_join(%s, %s, %s, %s)", (person, grp, sa, sb))
        c.execute("SELECT core_sign_record(%s, 'join', 1, NULL)", (h,))
        return {"joined": True, "person": person, "group": grp, "signers": sorted({sa, sb}), "hash": h}
    try: return requests.once(sa, run, rid, dry, h)
    except psycopg.Error as e: raise errors.db_fail(e, sa) from e


def erase(caller, a, rid=None, dry=False):
    signer, d, h = verify_press(a)
    if d["act"] != "erase": raise errors.Fail(400, "erase takes a signed content with act: erase")
    return erase_signed(signer, d, h, rid, dry)
