"""A chain of runs: its id, what it already did, and the loop that stops it."""

import json

from core.api.language import check
from core.api.language import clock
from core.api.language import forms
from core.api.language.ops import core
from core.api.language.ops import shape
from core.api.language import values
from core.api.runs import state

def item_cause(aid, rev, item, depth, event=None, chain=None):
    """The cause of every write made for one work item, the worker's bookkeeping included. chain: the item's chain {id, by, seen};
    Steps.wrote adds each write's own fingerprint."""
    c = {"automation": str(aid), "rev": rev if forms.is_int(rev) and rev >= 1 else 1, "item": str(item),
         "depth": depth if forms.is_int(depth) and depth >= 1 else 1}
    if forms.is_int(event): c["event"] = event
    if valid_chain(chain): c["chain"] = {"id": chain["id"], "by": chain["by"], "seen": list(chain["seen"])}
    return c


def valid_chain(ch): return isinstance(ch, dict) and check.check_chain(ch) is None


def fingerprint(aid, node, what):
    """One write in a chain: (automation, node, what it writes) -> 16 hex digits. The same again in one chain is a loop."""
    return state.sha("%s|%s|%s" % (aid, node, json.dumps(what, sort_keys=True, separators=(",", ":"), default=str)))[:16]


def stable(tpl, val, ctx=None):
    """What a fingerprint compares: the written value, with each piece the step makes anew on every run ({now}, {new}) kept as its template,
    so a write of "the time now" or "a fresh id" is the same value each time. An operation that reads the clock keeps its template and its
    data (values.fingerprint_value), so a changed copy in it is still a new write."""
    if isinstance(tpl, dict) and (clock.is_now(tpl) or values.is_new(tpl)): return {"template": tpl}
    if core.uses_clock(tpl): return {"template": tpl, "data": values.fingerprint_value(tpl, ctx or {})}
    if isinstance(tpl, dict) and isinstance(val, dict) and not values.is_copy(tpl) and not shape.is_op(tpl): return {k: stable(tpl.get(k), v, ctx) for k, v in val.items()}
    if isinstance(tpl, list) and isinstance(val, list) and len(tpl) == len(val): return [stable(t, v, ctx) for t, v in zip(tpl, val, strict=False)]
    return val
