"""What a run started by a trigger may read: the views a trigger names, and whether the run sees enough of them."""

from core.api.language import ops as core
from core.api.language import repeats
from core.api.language import when_written as language_triggers
from core.api.records import nodes as records_nodes


def views(a):
    """an automation's node once for each of its triggers, its body with that one trigger and `t` its place in the list; a node whose
    automation has a single trigger is itself"""
    b = records_nodes.body_of(a)
    if not isinstance(b.get("trigger"), list): return [a]
    return [dict(a, body=v, t=i) for i, v in enumerate(language_triggers.views(b))]


def view_of(a, inp):
    """the automation as the trigger that queued a work item left it (the item's input names its place, `t`); None when it has no such trigger"""
    b = records_nodes.body_of(a) if isinstance(a, dict) else {}
    if not isinstance(b.get("trigger"), list): return a
    v = language_triggers.view(b, (inp or {}).get("t") if isinstance(inp, dict) else None)
    return None if v is None else dict(a, body=v, t=inp["t"])


def reads_trigger(ab):
    """the automation's steps name the trigger node or copy from record, prev or fact"""
    def walk_(x):
        if isinstance(x, dict):
            if "copy" in x and isinstance(x["copy"], str) and x["copy"] != "cursor" and x["copy"].split(".")[0] not in repeats.ROOTS: return True
            if any(p.split(".")[0] not in repeats.ROOTS for p in core.paths(x)): return True   # an op tree's get is a copy
            if any(k in ("on", "in", "src", "dst", "to") and v == "record" for k, v in x.items()): return True
            return any(walk_(v) for v in x.values())
        if isinstance(x, list): return any(walk_(v) for v in x)
        return False
    return walk_(ab.get("steps")) or walk_(ab.get("on_fail"))


def see_enough(tr, held, ctx, person):
    """True when `see` is enough on the node a request works on: only under a grant trigger or a for_each.grant schedule, and only when that
    node is the matched person's own Person and the request is made `as` that person (sign-in gives run_as `see` on it). Any other node
    still needs change. ctx.trigger.person is set by run() only after grant_owner found that person again with their Grant good, and
    check_grant reads the Grant again before each send."""
    fe = tr.get("for_each") if isinstance(tr.get("for_each"), dict) else {}
    return bool(held) and bool(tr.get("grant") or fe.get("grant")) and held == (ctx.get("trigger") or {}).get("person") == person
