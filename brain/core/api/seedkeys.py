"""seedkeys.py · stable seed keys -> node ids, the one formula: a seed node is the operator's node at the seed key, so its id is
core_key_id(key) as the operator (core/sql/23-own-ids.sql, schema step 12): key_id(OPERATOR, key) below.

brain-api finds what it needs (the operator, its group, the panel frame, the path map) by these keys through the core, never
from a local file, so nothing deployment-specific is baked into an image. A key whose node is not landed simply reads as 404.
"""
import hashlib, uuid
from client import fid

SEED_NS = uuid.UUID("6f1d3c52-2a7e-5b8e-9c41-0b7e5d1a2c33")
OPERATOR = fid(1)   # the operator: brain-api sets it at start from the database (core_operator(), named at install); this default
                    # is the stand fixture's root, for offline tests only
KEY_NS = "4f6b1f6e-6c1a-4c55-9a0b-1d2b7e7c0b12"


def key_id(caller, key):
    """the core's derivation (core_key_id in core/sql/23-own-ids.sql): sha256 of NS:caller:key, first 16 bytes, uuid v8"""
    h = bytearray(hashlib.sha256(("%s:%s:%s" % (KEY_NS, str(uuid.UUID(str(caller))), key)).encode()).digest()[:16])
    h[6] = (h[6] & 15) | 128; h[8] = (h[8] & 63) | 128
    return str(uuid.UUID(bytes=bytes(h)))


def space_key_id(space, key):
    """a node in a group's key space (core_space_key_id in core/sql/37-space-keys.sql, schema step 26): sha256 of NS:space:<space>:key"""
    h = bytearray(hashlib.sha256(("%s:space:%s:%s" % (KEY_NS, str(uuid.UUID(str(space))), key)).encode()).digest()[:16])
    h[6] = (h[6] & 15) | 128; h[8] = (h[8] & 63) | 128
    return str(uuid.UUID(bytes=bytes(h)))


def sid(key): return key_id(OPERATOR, key)
