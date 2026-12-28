"""Steps that write a total over linked records."""

from core.api.language import clock
from core.api.language import compare
from core.api.language import paths
from core.api.language import reduce
from core.api.language import totals
from core.api.language import values
from core.api.records import nodes as records_nodes
from core.api.request import errors
from core.api.request import context
from core.api.runs import fan_out
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import rows
from core.api.runs import step_kinds as runs_steps

REDUCE_BATCH = 50   # ids in one read of linked nodes: records/nodes.py NODES_MAX


class TotalSteps:

    def tally(s, st, ctx, me, cause):
        """tally: a total on the node `on`, worked out from the table node `table` (language/totals.py). The table is that node's data, and
        the operator must have written its current revision. A target is tallied once: a repeat with the same answer writes nothing, and any
        other answer is refused, so a correction is a new node, never an edit."""
        nid = runs_steps.resolve(st["on"], ctx, s.op); n = records_nodes.node_or_none(me, nid)
        if not n: raise outcomes.Refused("run_as may not see the target node")
        if not n.get("can_change"): raise outcomes.Refused("run_as may not change the target node")
        tid = runs_steps.resolve(st["table"], ctx, s.op); tn = records_nodes.node_or_none(me, tid)
        if not tn or not isinstance(records_nodes.body_of(tn).get("choose"), dict) or not loading.by_operator(tn): raise outcomes.Refused("the table node is not one the operator wrote")
        val = lambda v: (lambda ok, x: x if ok else None)(*values.value(v, ctx))
        inputs = {}
        for k, v in st["inputs"].items():
            ok, x = values.value(v, ctx)
            if ok: inputs[k] = x
        span = ((None, None, val(st["minutes"]), None) if "minutes" in st else (None, None, None, val(st["microminutes"])) if "microminutes" in st
                else (val(st["start"]), val(st["end"]), None, None))
        got = dict(totals.tally(records_nodes.body_of(tn), span[0], span[1], inputs, st.get("only"), st.get("variant"), span[2], span[3]), table=tid)
        b = records_nodes.body_of(n)
        if st.get("close"):
            # Close an open target: only from the state open, once. The same answer again writes nothing and any other is refused; a closed
            # one is never opened or tallied again. An answer that needs reconciliation keeps the open total.
            if got["state"] == totals.RECON:   # the target stays open, so a later correct close lands
                got = {k: v for k, v in got.items() if not k.startswith("total_") and k not in ("state", "reason")}
                got["reconcile"] = totals.RECON
            else:
                got["state"] = "closed"; got["result"] = got.pop("reason", None) or totals.TALLIED
                if "outcome" in st: got["outcome"] = st["outcome"]
            if b.get("state") != "open":
                if all(k in b and b[k] == v for k, v in got.items()): return
                raise outcomes.Refused("the target is not open: a closed one stays closed")
            b.update(got)
            runs_steps.act(me, [{"op": "edit", "id": nid, "rev": n["rev"], "body": b}], cause); return
        if b.get("state") in (totals.TALLIED, totals.NOTHING, totals.RECON, "open", "closed") or any(k.startswith("total_") for k in b):
            if all(k in b and b[k] == v for k, v in got.items()): return
            raise outcomes.Refused("the target is tallied already: it is never tallied again")
        b.update(got)
        runs_steps.act(me, [{"op": "edit", "id": nid, "rev": n["rev"], "body": b}], cause)

    def reduce_step(s, i, st, ctx, ab, aid, item, cause):
        """reduce: onto one subject, or (on each_linked: a linked node changed) onto each subject linked to it. Its cause is taken only when
        it writes: its own edit may queue it again, and that run writes nothing."""
        me = ab["run_as"]
        if fan_out.is_fanout(st["on"]): return s.reduce_each(st, ctx, aid, item, cause, me)
        nid = runs_steps.resolve(st["on"], ctx, s.op)
        s.reduce(st, nid, me, lambda: s.wrote(ctx, cause, aid, nid, ["step", "reduce"]), clock.clock_of(ctx).timestamp())

    def reduce_each(s, st, ctx, aid, item, cause, me):
        """reduce with `on` each_linked: the subjects linked to the node that changed (fanout: read as run_as, each once, at most
        fanout_nodes), each reduced as one subject is. A subject refused is noted on the item and the others go on; the step is refused only
        when every subject was. Each write goes through the loop guard with its own subject."""
        ids, capped, large, _cursor = fan_out.fanout(me, st["on"], ctx, s.op)
        if capped: loading.record(s.wid, item, {"op": "fanout-" + capped, "written_at_most": loading.LIMS["fanout_nodes"]}, cause)
        for nid in large: loading.record(s.wid, item, {"op": "fanout-skipped", "node": nid, "why": "too large to read"}, cause)
        done, why = 0, None
        for nid in ids:
            try: s.reduce(st, nid, me, lambda nid=nid: s.wrote(ctx, cause, aid, nid, ["step", "reduce"]), clock.clock_of(ctx).timestamp()); done += 1
            except loading.Loop: raise
            except outcomes.Refused as e: why = str(e); loading.record(s.wid, item, {"op": "fanout-skipped", "node": nid, "why": why[:200]}, cause)
            except errors.Fail as f:
                if f.status >= 500: raise
                why = "the core refused the write (%d)" % f.status; loading.record(s.wid, item, {"op": "fanout-skipped", "node": nid, "status": f.status}, cause)
        if ids and not done: raise outcomes.Refused(why or "every node refused")

    def reduce(s, st, nid, me, cause, now_s):
        """The nodes linked to nid by one link kind in one direction, read as run_as, aggregated (language/reduce.py) and written to nid's
        own fields in one edit at the revision read; nothing is written when they hold that already. A linked node that run_as may not read,
        or that is too large to read in one answer, is passed on as unread. Every link is read, or the step is refused: no partial aggregate
        is written. cause: called only when it writes. now_s: the run's clock, for age_over."""
        nodes, n = s.linked_bodies(st, nid, me)
        v, d = reduce.reduce_of(st, nodes, now_s)
        # an operation that did not compute: nothing is written
        if v is paths.MISSING: raise outcomes.Refused("reduce: agg did not compute")
        b = records_nodes.body_of(n); want = {st["write"]: v}
        if "write_detail" in st: want[st["write_detail"]] = None if d is paths.MISSING else d
        if all(k in b and compare._same(b[k], x) for k, x in want.items()): return
        b.update(want)
        runs_steps.act(me, [{"op": "edit", "id": nid, "rev": n["rev"], "body": b}], cause())

    def linked_bodies(s, st, nid, me):
        """For reduce: (the linked bodies in link order, None for each one run_as lists but may not read; nid as run_as reads it).
        Everything is read as run_as: the links it may list (an ended link or a link to an ended node is left out), then their nodes
        REDUCE_BATCH at a time, with only the top-level fields that where, take and detail use. Every link is read, or the step is refused."""
        q = {"include": ["body", "links"], "link_kind": [str(st["link"])], "links_limit": ["1000"]}
        ids, n, after = [], None, None
        for _ in range(loading.LIMS["fanout_reads"]):
            if after: q["links_after"] = [after]
            try: got = records_nodes.get_node(me, str(nid), q)
            except errors.Fail as f:
                if f.status == 404: raise outcomes.Refused("run_as may not see the node the step reduces onto") from f
                raise
            n = n or got
            ids += [l["id"] for l in got.get("links") or [] if l.get("kind") == st["link"] and l.get("dir") == st["dir"] and not l.get("ended") and l.get("id") not in ids]
            after = got.get("links_next")
            if not after: break
        else: raise outcomes.Refused("the links to reduce are more than one step reads (limits: fanout_reads)")
        if not n.get("can_change"): raise outcomes.Refused("run_as may not change the node the step reduces onto")
        return s.bodies_of(st, ids, me), n

    def bodies_of(s, st, ids, me):
        """The bodies of ids as run_as reads them, with only the top-level fields reduce uses. None for one it may not read; an ended one is
        left out."""
        w = st["where"]; ps = [w["age_over"]["time"], w["age_over"]["span"]] if "age_over" in w else [w["path"]]
        fs = sorted({p.split(".")[0] for p in ps + [st[k] for k in ("detail", "take") if k in st]})
        out = {}
        for k in range(0, len(ids), REDUCE_BATCH):
            chunk = ids[k:k + REDUCE_BATCH]
            got = records_nodes.get_nodes(me, {"ids": [",".join(chunk)], "include": ["body"], "fields": [",".join(fs)]})
            if got.get("unread"): raise outcomes.Refused("the linked nodes are more than one step reads (unread)")
            for x in got.get("nodes") or []: out[x["id"]] = "ended" if x.get("ended") else records_nodes.body_of(x)
        return [out.get(i) for i in ids if out.get(i) != "ended"]

    def answered(s, item, rid):
        """This run kept an ok answer to the request rid: its writes were made, and are not made again. The run's notes are read once per
        claim (context.LOCAL.answered): what this claim answers itself is not asked again"""
        got = getattr(context.LOCAL, "answered", None)
        if got is None or got[0] != item:
            got = context.LOCAL.answered = (item, {b.get("request_id") for b in rows.noted(s.wid, item) or [] if b.get("kind") == "answer" and b.get("status") == "ok"})
        return rid in got[1]

    def newest(s, nid, kind, pred, caller=None):
        n = records_nodes.node_or_none(caller or s.hand(nid), nid, [kind])   # read as the operator, unless only the node's writer sees it
        for f in (n or {}).get("facts", []):                      # newest first
            if isinstance(f.get("body"), dict) and pred(f): return f
        return None
