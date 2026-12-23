"""limits.py · the operator's Limits record: every policy limit the core applies, read from data, never from code
(the core has no limit constants). Its contract: shared/contracts/limits.v1.

The record is one node at the operator's key operator:limits (seedkeys.sid), kind Limits, trusted only when its current revision was
written by the operator (as the settings node, server.settings):
    {"kind": "Limits", "values": {<name>: <whole number>, ...}, "ceilings": {<name>: <whole number>, ...}}
Every entry of `values` and `ceilings` is a whole number >= 0. `values` has every name in NAMES, each at or above its floor.
`ceilings` (optional) names how far an automation's own `needs` may raise a name in RAISABLE; a name with no ceiling cannot be
raised. A name not in NAMES is kept and not read: the operator writes a new name into the record before the code that reads it
rolls out, so nothing stops in between. The core knows the names, never the numbers: the operator seeds each name at the value
the core had in code before, so nothing differs on the day it moves into data.

read() -> (values, ceilings, None) or (None, None, why). Missing or invalid: the worker starts no automation (worker.Worker.on) and
every caller that needs a limit refuses, so a broken record stops work loudly instead of running unbounded. The record is read through
server.pub_node, which the listener keeps true, so an operator's edit is seen on the next read."""
import json

S = None                      # the server, set where server.py sets the others
KEY = "operator:limits"

NAMES = {
    "automation_steps": 1,          # steps in one automation
    "automation_on_fail": 1,        # on_fail steps in one automation
    "request_pieces": 1,            # pieces of one answer a request step reads (mapping next.limit: its default and its top)
    "mapping_items": 1,             # items one mapping writes from one answer (mapping max_items: its top)
    "mapping_items_default": 1,     # the same for a mapping that names no max_items
    "schedule_min_seconds": 1,      # the least seconds of a schedule (trigger every)
    "schedule_max_seconds": 1,      # the longest schedule
    "now_plus_days": 1,             # how far ahead {now, plus_days} may reach
    "due_lead_seconds": 0,          # how far ahead a for_each due may look
    "for_each_nodes": 1,            # nodes one schedule slot of a for_each queues
    "fanout_nodes": 1,              # nodes one work item writes over all its each_linked steps
    "fanout_reads": 1,              # reads of links in one each_linked step
    "fanout_items": 1,              # work items one each_linked step may take (its `items`), fanout_nodes each (2 Dec 2026)
    "scope_hops": 1,                # how many `in` hops a node may be from an automation's scope
    "scope_nodes": 1,               # collections read upward from a node when its scope is checked
    "list_nodes": 1,                # nodes in one list read (the automations, a scope's or a space's nodes)
    "request_retries": 0,           # tries again of one request answered failed
    "busy_retries": 0,              # tries again of one mapped write the core answered busy (503)
    "busy_retries_piece": 0,        # such tries in one piece of an answer
    "creator_try": 1,               # group members looked at for a Collection's creator
    "chain_seen": 1,                # writes one chain path may carry (cause.chain.seen)
    "chain_revisits": 1,            # times one automation step may run again along one chain
    "chain_work_per_minute": 1,     # work items queued per minute for one starter of chains (a person, or the node a hook landed on)
    "made_people": 0,               # live people one owner made (sign-in's made people)
    "grant_days": 1,                # days a grant of read lasts
    "place_save_s": 1,              # seconds between two saves of the worker's stream place
    "grants_read": 1,               # grants one node read lists when the caller names no grants_limit, and the most it may name
    "find_scan": 1,                 # index entries one find reads a key before it answers with a cursor (seq order)
    "find_sort_nodes": 1,           # candidates a find in another order sorts in one call; above it 400 sort_ceiling
    "get_bytes": 1,                 # bytes one node read, nodes read, find or search answers when the caller names no max_bytes, and the most it may name
    "tool_get_bytes": 1,            # the same default at the tool door (get_node, get_nodes, find, search, brain_object); at most get_bytes
    "life_batch": 1,                # nodes or grants the cascade and the collector take in one transaction
    "life_batches": 1,              # transactions of life_batch each of them runs in one tick, at most
}
# Names a record may lack (13 Dec 2026): name -> (floor, the value when absent). Validated only when present, so a record written
# before the name existed passes check exactly as before and the code rolls out in any order; the seed carries the same value.
OPTIONAL = {
    "now_plus_minutes": (1, 60),    # how far ahead {now, plus_minutes} may reach (automation and tool step values)
}
RAISABLE = ("automation_steps", "automation_on_fail", "request_pieces", "for_each_nodes", "fanout_nodes")


def _whole(v): return isinstance(v, int) and not isinstance(v, bool)


def _optional_low(v):
    """why an OPTIONAL name present in values is below its floor, or None"""
    for k, (lo, _) in OPTIONAL.items():
        if k in v and v[k] < lo: return "values.%s is not a whole number >= %d" % (k, lo)
    return None


def _with_optional(v):
    """values as read: every name in NAMES, and each OPTIONAL name, its value when present, else its value when absent"""
    return dict({k: v[k] for k in NAMES}, **{k: v.get(k, dv) for k, (_, dv) in OPTIONAL.items()})


def _check_shape(v, c):
    """the first fault in the shape of values and ceilings, else None"""
    if not isinstance(v, dict): return "values is not an object"
    if not isinstance(c, dict): return "ceilings is not an object"
    for side, d in (("values", v), ("ceilings", c)):
        for k, x in d.items():
            if not _whole(x) or x < 0: return "%s.%s is not a whole number >= 0" % (side, k)
    for k, lo in NAMES.items():
        if k not in v or v[k] < lo: return "values.%s is not a whole number >= %d" % (k, lo)
    return _optional_low(v)


def _check_ceilings(v, c):
    for k, x in c.items():
        if k not in NAMES: continue                       # kept, not read: the code that reads it rolls out later
        if k not in RAISABLE: return "ceilings.%s: only %s may be raised" % (k, str(RAISABLE))
        if x < v[k]: return "ceilings.%s is below values.%s" % (k, k)
    if v["mapping_items_default"] > v["mapping_items"]: return "mapping_items_default is above mapping_items"
    if v["schedule_min_seconds"] > v["schedule_max_seconds"]: return "schedule_min_seconds is above schedule_max_seconds"
    if v["tool_get_bytes"] > v["get_bytes"]: return "tool_get_bytes is above get_bytes"
    return None


def check(b):
    """(values, ceilings, None) when b is a valid Limits body, else (None, None, why)"""
    if not isinstance(b, dict) or b.get("kind") != "Limits": return None, None, "the record is not a Limits node"
    v, c = b.get("values"), b.get("ceilings", {})
    why = _check_shape(v, c) or _check_ceilings(v, c)
    if why: return None, None, why
    return _with_optional(v), {k: x for k, x in c.items() if k in NAMES}, None


def read():
    """the operator's Limits record, read as "all" (pub_node: kept true by the change listener). -> (values, ceilings, why)"""
    nid = S.seedkeys.sid(KEY)
    try:
        seen, by, body = S.pub_node(nid)              # by: the current revision's writer (pub_node reads it, no second read)
        if not seen: return None, None, "no Limits record at %s" % KEY
        if not S.op_member(by): return None, None, "the Limits record's current revision was not written by the operator"
        return check(json.loads(body))
    except S.Fail as f:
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
