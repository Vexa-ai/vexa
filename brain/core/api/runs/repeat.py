"""One step done once for each of many: the linked records or the members of a list its `each` names."""

import json

from core.api.language import repeats
from core.api.language import values
from core.api.records import nodes as records_nodes
from core.api.request import errors
from core.api.runs import fan_out
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import state as runs_state


def tag(ctx):
    """What tells one repetition of a step from another in every id and fingerprint the step makes; "" outside an `each`."""
    return "/each/%s" % ctx["_each"] if ctx.get("_each") else ""


def members(xs):
    """Each member of a list with a name of its own: its content, and a count when the same content stands there again. So a run taken again
    after the list changed gives a member the ids it had, whatever its place."""
    seen: dict = {}
    for x in xs:
        k = runs_state.sha(json.dumps(x, sort_keys=True, separators=(",", ":"), default=str))[:16]
        n = seen[k] = seen.get(k, 0) + 1
        yield (k if n == 1 else "%s-%d" % (k, n)), x


class Repeat:

    def repeat(s, i, st, ctx, ab, aid, item, cause):
        """The step for each member, one after another, each with its own writes. A member refused or failed is noted on the work item and
        the others go on; the step ends in that refusal or failure only when no member succeeded. One work item repeats at most fanout_nodes
        times over all its steps, and a step that reaches outside at most request_pieces; that some were left over is noted. A loop stops
        the run."""
        me, one = ab["run_as"], {k: v for k, v in st.items() if k not in repeats.WORDS}
        most = ctx["lim"]["fanout_nodes"]; left = ctx.setdefault("fanout_left", most)
        if st["action"] in outcomes.OUTSIDE: left = min(left, ctx["lim"]["request_pieces"])
        todo, more = s.each_of(st["each"], ctx, me, left, item, cause)
        if more: loading.record(s.wid, item, {"op": "each-capped", "done_at_most": left}, cause)
        ctx["fanout_left"] -= len(todo)
        results, last = [], None
        for n, (key, each) in enumerate(todo):
            try:
                if "id" in each:
                    r = records_nodes.node_or_none(me, each["id"])
                    if not r or r.get("ended"): raise outcomes.Refused("run_as may not see the record")
                    each = dict(each, record=records_nodes.body_of(r))
                ctx["each"], ctx["_each"] = each, key
                results.append(s.step_once(i, one, ctx, ab, aid, item, cause))
            except loading.Loop: raise
            except (outcomes.Refused, outcomes.Failed) as e: last = e
            except errors.Fail as f:
                if f.status >= 500: raise
                last = outcomes.Refused("the core refused the write (%d)" % f.status)
            else: continue
            finally: ctx.pop("each", None); ctx.pop("_each", None)
            outside = ctx.pop("_outside_reason", None)
            loading.record(s.wid, item, dict({"op": "each-skipped", "at": n, "why": str(last)[:200]}, **({"node": each["id"]} if "id" in each else {})), cause)
        if last is not None and not results:
            if outside: ctx["_outside_reason"] = outside
            raise last
        return {"all": results}

    def each_of(s, e, ctx, me, left, item, cause):
        """-> ([(name, {id} or {item})], whether some were left over)"""
        if "list" in e:
            ok, xs = values.value(e["list"], ctx)
            if not ok or not isinstance(xs, list): raise outcomes.Refused("each: there is no list there")
            return [(k, {"item": x}) for k, x in members(xs[:left])], len(xs) > left
        if left <= 0: return [], True
        ids, note, large, _ = fan_out.fanout(me, e, ctx, s.op, left)
        for nid in large: loading.record(s.wid, item, {"op": "each-skipped", "node": nid, "why": "too large to read"}, cause)
        return [(nid, {"id": nid}) for nid in ids], note is not None
