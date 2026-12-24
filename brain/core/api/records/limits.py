"""The operator's limits, kept as one record.

Every policy limit the core applies is read from this record, never from code: the core knows the names, never the numbers. Its
contract: shared/contracts/limits.v1.

The record is one node at the operator's key operator:limits (records/keys.py sid), kind Limits, trusted only when its current revision
was written by the operator:
    {"kind": "Limits", "values": {<name>: <whole number>, ...}, "ceilings": {<name>: <whole number>, ...}}
Every entry of `values` and `ceilings` is a whole number >= 0. `values` has every name in NAMES, each at or above its floor.
`ceilings` (optional) names how far an automation's own `needs` may raise a name in RAISABLE; a name with no ceiling cannot be
raised. A name not in NAMES is kept and not read: the operator writes a new name into the record before the code that reads it
rolls out, so nothing stops in between.

read() -> (values, ceilings, None) or (None, None, why). Missing or invalid: the worker starts no automation (runs/worker.py on) and
every caller that needs a limit refuses, so a broken record stops work loudly instead of running unbounded. The record is read through
records/bytes.py pub_node, which the listener keeps true, so an operator's edit is seen on the next read."""

import json

from core.api.records import bytes as records_bytes
from core.api.records import keys
from core.api.records import writers
from core.api.records.limit_rules import NAMES, OPTIONAL, RAISABLE, check
from core.api.request import errors

__all__ = ("KEY", "NAMES", "OPTIONAL", "RAISABLE", "Missing", "check", "get", "read")

KEY = "operator:limits"


def read():
    """the operator's Limits record, read as "all" (pub_node: kept true by the change listener). -> (values, ceilings, why)"""
    nid = keys.sid(KEY)
    try:
        seen, by, body = records_bytes.pub_node(nid)              # by: the current revision's writer (pub_node reads it, no second read)
        if not seen: return None, None, "no Limits record at %s" % KEY
        if not writers.op_member(by): return None, None, "the Limits record's current revision was not written by the operator"
        return check(json.loads(body))
    except errors.Fail as f:
        if f.status == 503: raise                         # busy is busy, not "no record"
        return None, None, "the Limits record could not be read (%d)" % f.status
    except (ValueError, TypeError, AttributeError): return None, None, "the Limits record is not JSON"


def get(name):
    """one value from the current record; a missing or invalid record raises Missing (every caller refuses)"""
    v, _, why = read()
    if v is None: raise Missing(why)
    return v[name]


class Missing(Exception):
    pass
