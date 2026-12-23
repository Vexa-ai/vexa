"""brain-api · put bytes, and the two doors: sign and erase (20 Nov 2026). Same rules as server.py: no access rule lives here;
every write is plain SQL (or a core function) run as the caller, and the core's checks decide.

put bytes  An edit of the node's body at the revision read, through the same write() as put node: the body becomes
           {"content": <base64>, "encoding": "base64", "content_type": ...}, which get bytes already serves. Cap: MAX_BYTES raw.
           No file store yet: a real one needs a content-addressed blob store keyed by hash, with the node body holding
           {hash, size, content_type}; get bytes then checks the node and streams the blob.
sign       A person's press: {content, signer, sig}. `content` is the exact text signed (JSON: {"v":1,"act":"batch"|"erase",
           ..., "nonce", "exp"}); `sig` is Ed25519 over its UTF-8 bytes with the PERSON's key (never the session token's key).
           The core runs the act with the signer as caller, in one transaction with a record fact on the signer's node
           (source `sign`: {op: signed-act, hash, act, result}). A repeat of the same content is refused.
join       {"act":"join","person","group"} with presses [{signer, sig}], one or two over the same text: core_join
           (core/sql/14-join.sql) lands the member link when the presses hold change on both ends.
erase      A signed act {"act":"erase","who":<signer>}: core_erase_self (core/sql/13-erase.sql) runs as the signer.

STAND-IN: the person-key registry is a directory of <uuid>.pub (PEM) files, PERSON_KEYS (default: next to the API's public
key, persons/). The real registry is identity's (passkeys), read through identity's seam.
"""
import base64, hashlib, json, os, time
import psycopg
import testsigner

S = None   # the server module, set by server.py
MAX_BYTES = 1 << 20
ACTS = ("batch", "erase", "join")
# the signed content of each act (every one also carries v: 1, act, nonce, exp); sealed with the contract (shared/contracts/api.v1)
ACT_FIELDS = {"batch": ("ops",), "erase": ("who",), "join": ("person", "group")}


def person_keys_dir():
    return os.environ.get("BRAIN_PERSON_KEYS") or os.path.join(os.path.dirname(os.environ.get("BRAIN_PUBKEY", ".")), "persons")


# ---- put bytes ------------------------------------------------------------------------------------------------------------
def put_bytes(caller, nid, a, rid=None, dry=False):
    if not isinstance(a.get("content"), str): raise S.Fail(400, "content is base64 text")
    try: raw = base64.b64decode(a["content"], validate=True)
    except Exception as exc: raise S.Fail(400, "content is not base64") from exc
    if len(raw) > MAX_BYTES: raise S.Fail(413, "bytes over the cap", cap=MAX_BYTES, size=len(raw))
    ct = a.get("content_type") or "application/octet-stream"
    if not isinstance(ct, str) or "\n" in ct or "\r" in ct: raise S.Fail(400, "bad content_type")
    body = {"content": a["content"], "encoding": "base64", "content_type": ct, "size": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest()}
    if nid is None: r = S.write(caller, [{"op": "node", "body": body}], rid=rid, dry=dry)[0]
    else: r = S.write(caller, [{"op": "edit", "id": nid, "rev": a.get("rev"), "body": body}], rid=rid, dry=dry)[0]
    return dict(r, size=len(raw), sha256=body["sha256"])


# ---- sign -----------------------------------------------------------------------------------------------------------------
def b64d(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def verify_press(a):
    """-> (signer, parsed content, hash). Refuses anything but a valid signature by a registered person over the exact text."""
    from cryptography.hazmat.primitives import serialization as SER
    content, sig, sq = a.get("content"), a.get("sig"), a.get("sig_pq")
    signer = S.U(a.get("signer"), "signer")
    if not isinstance(content, str) or not isinstance(sig, str):
        raise S.Fail(403, "an act runs only on a person's signature: content (the exact text) and sig are required")
    base = os.path.join(person_keys_dir(), signer)
    mode = testsigner.MODE
    # v2 (both signatures) is due when the mode needs it or the person has an ML-DSA key (no downgrade); a sig_pq sent picks it too
    v2 = mode == "require" or (mode == "accept" and os.path.exists(base + ".mldsa65.pub")) or sq is not None
    try:
        if v2 and mode == "off": raise ValueError
        with open(base + ".pub", "rb") as f: pub = SER.load_pem_public_key(f.read())
        pub.verify(b64d(sig), content.encode())
        if v2:
            with open(base + ".mldsa65.pub", "rb") as f: pq = SER.load_pem_public_key(f.read())
            pq.verify(b64d(sq), content.encode(), testsigner.PRESS_CTX)
    except Exception as exc:
        raise S.Fail(403, "no valid signature by this person over this content") from exc
    try: d = json.loads(content)
    except ValueError as exc: raise S.Fail(400, "content is not JSON") from exc
    if not isinstance(d, dict) or d.get("v") != (2 if v2 else 1) or d.get("act") not in ACTS: raise S.Fail(400, "content needs v: %d and act: batch, erase or join" % (2 if v2 else 1))
    if not isinstance(d.get("exp"), int) or d["exp"] < time.time(): raise S.Fail(403, "the signed content has expired (exp)")
    if not d.get("nonce"): raise S.Fail(400, "the signed content carries a nonce")
    return signer, d, hashlib.sha256(content.encode()).hexdigest()


SEEN = "SELECT 1 FROM fact WHERE node = %s AND source = 'sign' AND body @> %s::jsonb"


def sign(caller, a, rid=None, dry=False):
    if isinstance(a.get("presses"), list): return join(a, rid, dry)
    signer, d, h = verify_press(a)
    if d["act"] == "erase": return erase_signed(signer, d, h, rid, dry)
    if d["act"] == "join": return join(dict(presses=[{"signer": signer, "sig": a.get("sig"), "sig_pq": a.get("sig_pq")}], content=a.get("content")), rid, dry)
    ops = d.get("ops")
    if not isinstance(ops, list) or not ops: raise S.Fail(400, "a signed batch needs ops: a non-empty list")

    def pre(c):
        c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (h,))
        if c.execute(SEEN, (signer, json.dumps({"op": "signed-act", "hash": h}))).fetchone():
            raise S.Fail(409, "this signed content already ran", hash=h, reason="refused")
    def post(c, out):   # S3: the record is built by the core from typed values (core_sign_record), never from a caller's body
        return {"node": signer, "id": c.execute("SELECT core_sign_record(%s, 'batch', %s, %s)", (h, len(ops), caller)).fetchone()[0]}
    res = S.write(signer, list(ops), pre=pre, post=post, rid=rid, dry=dry)
    marks = {k: True for k in ("replayed", "dry_run") if isinstance(res[-1], dict) and res[-1].get(k)}   # C3a: as write() marked its answers
    return dict({"signer": signer, "hash": h, "results": res[:-1], "record": res[-1]}, **marks)


def erase_signed(signer, d, h, rid=None, dry=False):
    if d.get("who") != signer: raise S.Fail(403, "a person erases only themselves (who must be the signer); any other erase is OPEN")
    if not (dry or getattr(S.AGENT, "dry", False)): S.connections.erase_hooks(signer)    # no group webhook outlives its group or its maker (review group-hooks-1125, 25 Nov)
    if not (dry or getattr(S.AGENT, "dry", False)): S.connections.erase_connections(signer)   # nor a connection its holder
    try: return S.once(signer, lambda c: {"signer": signer, "hash": h, "receipt": c.execute("SELECT core_erase_self(%s)", (h,)).fetchone()[0]}, rid, dry, h)
    except psycopg.Error as e: raise S.db_fail(e, signer) from e


def join(a, rid=None, dry=False):
    """the two-press join: content {"v":1,"act":"join","person","group",nonce,exp}, presses [{signer, sig}] (one or two), all over
    the same exact text. core_join (core/sql/14-join.sql) lands the member link when the presses hold change on both ends."""
    ps = a.get("presses") or []
    if not 1 <= len(ps) <= 2 or not all(isinstance(p, dict) for p in ps): raise S.Fail(400, "presses: one or two {signer, sig}")
    got = [verify_press({"content": a.get("content"), "signer": p.get("signer"), "sig": p.get("sig"), "sig_pq": p.get("sig_pq")}) for p in ps]
    d, h = got[0][1], got[0][2]
    if d["act"] != "join": raise S.Fail(400, "presses go with act: join")
    person, grp = S.U(d.get("person"), "person"), S.U(d.get("group"), "group")
    sa = got[0][0]; sb = got[-1][0]
    def run(c):
        c.execute("SELECT core_kind_locks(%s::smallint[], NULL)", ([1, 5],))   # C3b: first, the member link's and the loan's (its end re-checks filing)
        c.execute("SELECT core_join(%s, %s, %s, %s)", (person, grp, sa, sb))
        return {"joined": True, "person": person, "group": grp, "signers": sorted({sa, sb}), "hash": h}
    try: return S.once(sa, run, rid, dry, h)
    except psycopg.Error as e: raise S.db_fail(e, sa) from e


def erase(caller, a, rid=None, dry=False):
    signer, d, h = verify_press(a)
    if d["act"] != "erase": raise S.Fail(400, "erase takes a signed content with act: erase")
    return erase_signed(signer, d, h, rid, dry)
