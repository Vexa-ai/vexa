"""A record's key in its key space, and the id that follows from it.

A seed node is the operator's node at a stable seed key, so its id is core_key_id(key) as the operator: key_id(OPERATOR, key) below.
brain-api finds what it needs (the operator, its group, the records packages land at seed keys) by these keys through the core, never
from a local file, so nothing deployment-specific is baked into an image. A key whose node is not landed simply reads as 404.
"""

import hashlib
import psycopg
import re
import uuid

from core.api.request import errors
from core.api.request import transaction

def learn_key(caller, key, space):
    """a key presented again for a node whose key is not kept: core_key_learn keeps it once (nothing when already kept)"""
    try:
        with transaction.tx(caller) as c: c.execute("SELECT core_key_learn(%s, %s)", (key, space))
    except psycopg.errors.InsufficientPrivilege: pass             # not the caller's to keep: kept when its owner presents it
    except (psycopg.Error, errors.Fail) as e:                       # kept when it is presented again; said, so a fault is seen
        print("keys: a key was not kept (%s)" % type(e).__name__, flush=True)


def key_find(caller, key):
    """the node key names for caller: own space, its groups, then the operator's; aliases first (core_key_find); None if none"""
    try:
        with transaction.tx(caller) as c: r = c.execute("SELECT core_key_find(%s, %s)", (key, OPERATOR)).fetchone()
    except psycopg.Error as e: raise errors.db_fail(e, caller) from e    # VX005: the 409 key_ambiguous
    return str(r[0]) if r and r[0] else None


def key_ids(caller, keys, of=None, space=None):
    """keys -> the nodes they name, each in one space: space=<group id> reads that group's key space; else `of` names whose
    keys: me (the default), operator, or an identity's id. core_key_find(key, s, own) answers the alias first in a space the caller
    reads, else the key's own id, and only a node the caller may see. A key that names none keeps its own id, so the read answers
    it missing."""
    if of is not None and space is not None: raise errors.Fail(400, "of or space, one of them")
    s, own = (transaction.U(space, "space"), False) if space is not None else (caller if of in (None, "me") else OPERATOR if of == "operator" else transaction.U(of, "of"), True)
    try:
        with transaction.tx(caller) as c: got = [c.execute("SELECT core_key_find(%s, %s, %s)", (k, s, own)).fetchone()[0] for k in keys]
    except psycopg.Error as e: raise errors.db_fail(e, caller) from e
    return [str(g) if g else key_id(s, k) if own else space_key_id(s, k) for g, k in zip(got, keys, strict=False)]


def fid(n):
    """a deterministic id for counter n, as the test fixture makes its ids"""
    h = hashlib.md5(str(n).encode(), usedforsecurity=False).hexdigest()
    x = "%012x7%s8%s" % (1700000000000 + n, h[13:16], h[17:32])
    return "%s-%s-%s-%s-%s" % (x[:8], x[8:12], x[12:16], x[16:20], x[20:])

OPERATOR = None     # the operator: brain-api sets it at start from the database (core_operator(), named at install); unset, no seed key is read
KEY_NS = "4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12"


def key_id(caller, key):
    """the database's derivation (core_key_id): sha256 of NS:caller:key, first 16 bytes, uuid v8"""
    h = bytearray(hashlib.sha256(("%s:%s:%s" % (KEY_NS, str(uuid.UUID(str(caller))), key)).encode()).digest()[:16])
    h[6] = (h[6] & 15) | 128; h[8] = (h[8] & 63) | 128
    return str(uuid.UUID(bytes=bytes(h)))


def space_key_id(space, key):
    """a node in a group's key space (core_space_key_id): sha256 of NS:space:<space>:key"""
    h = bytearray(hashlib.sha256(("%s:space:%s:%s" % (KEY_NS, str(uuid.UUID(str(space))), key)).encode()).digest()[:16])
    h[6] = (h[6] & 15) | 128; h[8] = (h[8] & 63) | 128
    return str(uuid.UUID(bytes=bytes(h)))


def sid(key): return key_id(OPERATOR, key)


KEY_NAME = re.compile(r"[a-z][a-z0-9_-]{0,63}")  # a key name, as connections/grants.py ENTRY_KEY
