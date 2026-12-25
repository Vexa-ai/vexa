"""The record of a person's identity at a provider."""

import hashlib
import json
import time
import uuid

from core.api.records import batch
from core.api.records import erase
from core.api.records import keys
from core.api.records import operations
from core.api.records import writers
from core.api.request import errors
from core.api.request import transaction
from core.api.signin import admit
from core.api.signin import pair
from core.api.signin import session

CREDENTIAL = "credential:"   # a sign-in's record: this prefix and the sha256 of its issuer and subject, a key in the operator's namespace
CLIVE: dict = {}                   # (k, person) -> (checked, live): credential_live's answers, kept PAIR_REVOKE_TTL seconds

# ---- one person, several sign-ins ---------------------------------------------------------------------------------------
# A sign-in is a credential of a person: the issuer's subject (iss, sub). A credential with no record signs in as the person its subject
# makes (admit.person_of, open_id, after_erase). A record sends it to one person instead: written only by the operator, once, when that
# person approved the code of a browser with the issuer's fresh proof of the credential. A record never names the operator, is never
# inferred from what two sign-ins have in common, and stops counting when the operator sets `ended` on it or its person is erased.
def credential_key(iss, sub):
    """a sign-in's key: the sha256, in hex, of its issuer (with or without https://: one issuer) and its subject"""
    return hashlib.sha256((str(iss).split("://")[-1] + "\0" + str(sub)).encode()).hexdigest()


def credential_read(k):
    """(body, by) of the record of sign-in k, read as the operator, or None. A fault raises"""
    with transaction.tx(keys.OPERATOR) as c:
        r = c.execute("SELECT body, by FROM node WHERE id = %s AND core_may_see(id)", (keys.sid(CREDENTIAL + k),)).fetchone()
    b = (json.loads(r[0]) if isinstance(r[0], str) else r[0]) if r else None
    return (b, r[1]) if isinstance(b, dict) else None


def credential_of(k, mode, quiet=True):
    """the person sign-in k was added to, or None: its record's current revision is the operator's (writers.op_writer, as for the invite
    list), it is not ended, its kind of sign-in is `mode` (None: any), and its person is neither the operator nor erased. quiet=False:
    a fault raises, so credential_live tells an unreachable database from a record that is gone"""
    try: r = credential_read(k) if isinstance(k, str) else None
    except Exception:
        if quiet: return None
        raise
    if not r or not writers.op_writer(r[1]) or r[0].get("ended") or (mode and r[0].get("m") != mode): return None
    try: p = str(uuid.UUID(r[0].get("person")))
    except Exception: return None
    return None if p == keys.OPERATOR or erase.erased(p) else p


def credential_live(k, p):
    """a seal of an added sign-in (a session's, or a connector token's) still names person p: credential_of, read at most every
    PAIR_REVOKE_TTL seconds per (k, p). The database unreachable: the last answer (none: live), as in pair.pair_revoked"""
    now = time.time()
    with session.LOCK:
        hit = CLIVE.get((k, p))
        if hit and now - hit[0] < pair.PAIR_REVOKE_TTL: return hit[1]
    try: live = credential_of(k, None, quiet=False) == p
    except Exception: live = bool(not hit or hit[1])
    with session.LOCK:
        if len(CLIVE) > 20000:
            for x in [x for x, v in CLIVE.items() if now - v[0] > pair.PAIR_REVOKE_TTL]: del CLIVE[x]
        CLIVE[(k, p)] = (now, live)
    return live


def credential_bind(k, p, mode, via=None):
    """the record of sign-in k for person p, written by the operator once, `see` on it for p (the person sees its sign-ins, the
    system acts on them); `via`: the record key of the sign-in that approved it (None: the person's first, unrecorded one), so a
    sign-in added against the person's will is followed to every sign-in it added in turn. A record that is there already is never
    rewritten here. -> True when the record names p"""
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try: batch.write(keys.OPERATOR, [{"op": "node", "key": CREDENTIAL + k, "body": {"kind": "Credential", "person": p, "m": mode, "via": via, "at": at}, "as": "r"},
                                       {"op": "link", "src": p, "dst": "r", "kind": "see"}])
    except (errors.Fail, operations.Existing): pass   # it is there already: read back below
    return credential_of(k, mode) == p


def unused(cfg, mode, e, sub, k):
    """a sign-in that may be added: no record of it at all (an ended one included: adding it again is the operator's edit), and the
    person it would sign in as on its own (person_of or open_id, then after_erase) is not the operator and has no node yet"""
    op = keys.OPERATOR
    try:
        if credential_read(k): return False
        p = admit.person_of(cfg, e, sub, op) if mode == "a" else admit.open_id(op, sub)
        p = admit.after_erase(p) if p else None
        if not p or p == op: return False
        with transaction.tx(p) as c: return not c.execute("SELECT 1 FROM node WHERE id = %s", (p,)).fetchone()
    except Exception: return False
