"""How a step writes and what it names: as the automation's identity, patient while the core is busy, refused once the item is lost;
and the targets a step names, resolved to node ids."""

import json
import time

from core.api.language import forms
from core.api.language import values
from core.api.records import batch
from core.api.records import keys as records_keys
from core.api.records import nodes as records_nodes
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.api.runs import outcomes
from core.api.runs import state as runs_state

# acting: as the worker (bookkeeping) or as an automation's identity (steps)
def act(caller, ops, cause=None, pre=None):
    """Writes ops as the caller, agent "worker", with core.cause on the transaction when given. pre(c): a check run first in the same
    transaction (an account target's checks)."""
    context.AGENT.v = "worker"; context.LOCAL.cause = json.dumps(cause) if cause else None
    # with a cause there is always a pre: a write without one may be grouped with others on another connection, which carries no cause
    own = caller is not None and caller == getattr(context.LOCAL, "run_as", None)
    if own and lease_lost(): raise outcomes.Refused(LOST)
    hands = getattr(context.LOCAL, "hands", None) if own else None
    if hands: context.AGENT.validate_effects = hands.later   # a model spoke in this run (agent/step.py)
    write = lambda: batch.write(caller, ops, pre=pre or (_alone if cause else None))
    try: r = past_locks(write) if own else write()
    except errors.Fail as f: f.of_write = True; raise
    finally:
        context.LOCAL.cause = None
        if hands: del context.AGENT.validate_effects
    # any committed write, by any caller: run() tries a step again only when none was made
    context.LOCAL.commits = getattr(context.LOCAL, "commits", 0) + 1
    # a run's own writes (its steps, as run_as), counted for its run fact
    if own:
        context.LOCAL.writes = getattr(context.LOCAL, "writes", 0) + sum(1 for o in ops if isinstance(o, dict) and o.get("op") in ("node", "edit"))
        context.LOCAL.applied = getattr(context.LOCAL, "applied", 0) + applied(ops, r)
    return r


def past_locks(write):
    """A run's write, made again while another one keeps a brain-wide lock it needs, as a release of packages does to its end
    (records/releases.py). Such a refusal took the whole write back, so nothing is written twice. No try begins past LOCK_BUSY_S: the refusal stands"""
    till, wait = time.monotonic() + runs_state.LOCK_BUSY_S, 0.5
    while True:
        try: return write()
        except errors.Fail as f:
            if getattr(f, "extra", {}).get("reason") != "lock_wait" or time.monotonic() + wait > till: raise
        runs_state.bump("retried"); time.sleep(wait); wait = min(wait * 2, 4.0)
        if lease_lost(): raise outcomes.Refused(LOST)


LOST = "the item's lease ran out or another worker holds it"


def lease_lost():
    """this run no longer holds its item (queue.py, Kept): another run of the item may be going on, so this one writes nothing more"""
    return bool(getattr(getattr(context.LOCAL, "kept", None), "lost", False))


def patient(read):
    """read(), tried again after a pause while the core refuses it for now"""
    for wait in runs_state.BUSY_WAITS[:runs_state.BUSY_STEP]:
        try: return read()
        except errors.Fail as f:
            if not errors.for_now(f) or lease_lost(): raise
        time.sleep(wait)
    return read()


def read_again(f, waits, kept, back):
    """Whether a step that f stopped is run again now, after the next pause of waits: a read of it was refused for now, and nothing of it is
    kept or sent (kept, and a copy of its ctx, back)"""
    if not kept or back is None or not errors.for_now(f) or getattr(f, "of_write", False) or lease_lost(): return False
    wait = next(waits, None)
    if wait is None: return False
    time.sleep(wait); return True


def refused_how(f):
    """the reason of a step the core refused: a read refused for now is not called a refused write"""
    busy = errors.for_now(f) and not getattr(f, "of_write", False)
    return (outcomes.BUSY if busy else "the core refused the write (%d)") % f.status


def applied(ops, r):
    """How many of ops the core applied, from write()'s answer (a refused write raises before this). A node at a key that is there already
    answers one result marked existing, and the whole batch is rolled back: 0. An end of a node already ended, or an unend of one not ended,
    wrote nothing. Every other op of a committed batch changed something."""
    if not isinstance(r, list) or len(r) != len(ops) or any(isinstance(x, dict) and x.get("existing") for x in r): return 0
    return sum(1 for o, x in zip(ops, r, strict=False) if isinstance(x, dict) and not (o.get("op") in ("end", "unend") and x.get(o["op"]) is None))


def _alone(c):
    """a check that checks nothing: a write given any pre runs in a transaction of its own, never grouped with others' on a
    connection that carries no cause"""


def hand_of(op):
    """Who put the automation of this run in force: the hand of the group whose package brought it, else the operator"""
    return (getattr(context.LOCAL, "auto", None) or {}).get("hand") or op


def resolve(t, ctx, op):
    """A target (record | copy | a key in a space | @seed: | id) -> a node id. Refused when it names nothing."""
    if t == "record":
        if not ctx.get("node"): raise outcomes.Refused("the step names the trigger node and this trigger has none")
        return ctx["node"]
    if values.is_copy(t):
        ok, v = values.value(t, ctx)
        if not ok or not isinstance(v, str) or not forms.UUID.match(v): raise outcomes.Refused("%s holds no node id" % t["copy"])
        return v
    if values.is_keyed(t):   # the node at prefix:key in the space identity's key space
        ok, v = values.value(t["key"], ctx)
        if not ok or not isinstance(v, (str, int)) or isinstance(v, bool) or not str(v): raise outcomes.Refused("the key's path is missing")
        nid = records_keys.space_key_id(resolve(t["space"], ctx, op), "%s:%s" % (t["prefix"], v))
        if "via" not in t: return nid
        n = records_nodes.node_or_none(ctx.get("run_as") or op, nid)   # one hop: the node id that this node carries in its `via` field
        if n and "by" in t:   # only when exactly the named identity wrote its current revision
            if str(n.get("by")) != t["by"]: raise outcomes.Refused("hop writer: the %s:%s node was last written by another than the named identity" % (t["prefix"], str(v)[:64]))
        elif n and n.get("by") not in (ctx.get("run_as") or op, hand_of(op)):   # a hop only through a node that run_as or the automation's own hand wrote last
            raise outcomes.Refused("the %s:%s node was last written by someone else" % (t["prefix"], str(v)[:64]))
        x = records_nodes.body_of(n).get(t["via"]) if n else None
        if not isinstance(x, str) or not forms.UUID.match(x): raise outcomes.Refused("no %s:%s to follow" % (t["prefix"], str(v)[:64]))
        return x
    if t.startswith("@seed:"): return records_keys.key_id(hand_of(op), t[6:])
    return t


def own_groups(me):
    """run_as (me) and every group it is a member of, at any depth, as the access rules read them (core_groups(), read as me): a set of ids.
    Not a walk from me's own node: an Identity may not see its own node (only the operator has a grant on it), and such a walk answers 404.
    Empty for an ended run_as, so it is a member of nothing."""
    with transaction.tx(me) as c:
        return {str(r[0]) for r in c.execute("SELECT unnest(core_groups())").fetchall()}
