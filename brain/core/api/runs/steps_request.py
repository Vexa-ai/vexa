"""The step that calls a service through the credential broker, and pages through its answer."""

import time
import uuid

from core.api.connections import broker as connections_broker
from core.api.language import check
from core.api.language import clock
from core.api.language import forms
from core.api.language import mapping as language_mapping
from core.api.language import paths
from core.api.language import steps as language_steps
from core.api.language import triggers as language_triggers
from core.api.language import values
from core.api.records import nodes as records_nodes
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import repeat
from core.api.runs import rows
from core.api.runs import steps as runs_steps
from core.api.runs import triggers

class RequestSteps:

    def kept_cursor_value(s, aid, mid, keep, nxt, item):
        """The kept cursor a request with this mapping goes on from; MISSING when none is kept. It is read by its key (run_kept), however
        many other places the automation keeps; one kept as a fact before that table is looked for among the newest facts"""
        if not mid: return paths.MISSING
        if keep:   # next.resume: the cursor the last slot left for this node
            f = s.kept_cursor(aid, mid, keep)
        elif nxt:   # next: the place this work item reached, kept per item, so an item claimed again goes on from there
            f = rows.kept_at(s.wid, aid, "cursor %s %s" % (mid, item)) or s.newest(
                aid, "cursor", lambda f: f["source"] == "worker" and f["body"].get("mapping") == mid and f["body"].get("item") == str(item))
        else:
            f = rows.kept_at(s.wid, aid, "cursor %s" % mid) or s.newest(
                aid, "cursor", lambda f: f["source"] == "worker" and f["body"].get("mapping") == mid and "item" not in f["body"])
        return f["body"]["value"] if f else paths.MISSING

    def request(s, i, st, ctx, ab, aid, item, cause):
        me = ab["run_as"]; asked = "%s/%d%s" % (item, i, repeat.tag(ctx)); rid = str(uuid.uuid5(connections_broker.NS, asked)); st = s.named_call(st, ctx)
        on = aid
        # `on` names a node that run_as may change (a per_person mapping puts its id in its fields); the answer lands on the item.
        if "on" in st:
            on = runs_steps.patient(lambda: runs_steps.resolve(st["on"], ctx, s.op)); tn = runs_steps.patient(lambda: records_nodes.node_or_none(me, on))
            if not tn or not tn.get("can_change"): raise outcomes.Refused("run_as may not change the node the answer is written on")
        mapping, mid = None, None
        if st.get("mapping"):
            mid, mapping = runs_steps.patient(lambda: s.mapping_of(st, ctx))
            # A Person is copied into node.in, or into an extra node's target, only where a create may copy one.
            trg = ab.get("trigger") or {}
            for nin in [mapping["node"]["in"]] + [e["target"] for e in mapping.get("nodes") or []]:
                if language_steps.is_account(nin) and values.is_copy(nin["of"]) and not (trg.get("on") == "fact" and (trg.get("fact_kind") == "hook"
                        or (trg.get("fact_kind") == "mapped" and nin["of"] == {"copy": language_steps.MAPPED_PERSON}))):
                    raise outcomes.Refused("a Person copied into node.in only on the hook fact, as for create")
        nxt = (mapping or {}).get("next")
        # one place is kept per run and mapping
        if nxt and ctx.get("_each"): raise outcomes.Refused("a mapping read in pieces is not repeated by each")
        # next.resume: on a scheduled for_each run the cursor is kept per (automation, for_each node, mapping), not per work item. Each slot
        # is a new item, so without this every slot would start at the first piece.
        tr0 = ab.get("trigger") or {}
        keep = str(ctx["node"]) if (nxt or {}).get("resume") is True and language_triggers.is_schedule(tr0) and tr0.get("for_each") \
            and isinstance(ctx.get("node"), str) and forms.UUID.match(ctx["node"]) else None
        cur = runs_steps.patient(lambda: s.kept_cursor_value(aid, mid, keep, nxt, item))
        args = {}
        for k, v in (st.get("args") or {}).items():
            ok, x = values.value(v, ctx, paths.MISSING if nxt else cur)
            if ok: args[k] = x
        person, grant = None, None
        if st.get("as") not in (None, "self"):
            ok, person = values.value(st["as"], ctx) if values.is_copy(st["as"]) else (True, st["as"])
            if not ok or not isinstance(person, str) or not forms.UUID.match(person): raise outcomes.Refused("as names no person")
            grant = s.check_grant(person, st["connection"], st["call"], me)
        # Under a Grant, run_as must still change the node the item works on, each time a request goes out: when its rights are taken back
        # its writes are refused, and the outside call must stop too. A hook item is the exception: its node is the operator's Connection
        # the hook landed on, which run_as only sees.
        tr = ab.get("trigger") or {}
        held = ctx.get("node") if grant and not (tr.get("on") == "fact" and tr.get("fact_kind") == "hook") else None
        if triggers.see_enough(tr, held, ctx, person): held = None   # the Grant is still read again before each send
        # The same request again by this automation in this chain is a loop (the step's names, its arguments, the person, the node the
        # answer is written on). Otherwise two automations answering each other would go on, with a new request id each time.
        cause = s.wrote(ctx, cause, aid, on, ["request", i, sorted((k, v) for k, v in st.items() if isinstance(v, str)), args, person])
        if not nxt:   # the kept answer: the next steps of this run copy from answer.*
            ctx["answer"] = s.piece(st, ctx, aid, me, on, mapping, mid, rid, args, person, grant, cause, item, held)
            return
        # next: the answer comes in pieces. Each piece is its own request, with an id made from the item, the step and the place, and is
        # mapped once like any request. An offset is the number of items the earlier pieces held, counted, never read from the answer. After
        # each piece the place reached is kept as a cursor fact that names the item; the last piece keeps an empty one. With next.resume
        # (keep: the for_each node) one cursor fact is kept per node and slot, at the last piece: an empty one at the end of the list, so
        # the next slot starts at the first piece again. With resume, reaching the limit with more left is no failure: the step is ok, and
        # the next slot goes on from the cursor kept.
        def mark(prid, value):
            if keep: return
            loading.record(s.wid, aid, {"kind": "cursor", "mapping": mid, "request_id": prid, "value": value, "item": str(item)}, cause)
        def kept(prid, value):
            loading.record(s.wid, aid, {"kind": outcomes.resume_kind(keep, mid), "mapping": mid, "request_id": prid, "value": value, "item": str(item), "node": keep}, cause)
        lim = nxt.get("limit", ctx["lim"]["request_pieces"])
        if "cursor" in nxt:
            def send(sent, arg):
                prid = rid if sent is None else str(uuid.uuid5(connections_broker.NS, "%s#%s" % (asked, sent)))
                ctx["answer"] = s.piece(st, ctx, aid, me, on, mapping, mid, prid, dict(args, **arg), person, grant, cause, item, held)
                return prid, ctx["answer"]
            return s.cursor_pieces(mapping, cur, lim, send, mark, kept if keep else None)
        # pages named by a token, or by the last item's value; the kept cursor is the next one, "" at the end
        if "token" in nxt or "last" in nxt:
            tok = cur if isinstance(cur, str) and cur else None
            reached = tok   # next.last with resume: the newest value read, kept at the end, so the cursor runs on
            for _ in range(lim):
                prid = rid if tok is None else str(uuid.uuid5(connections_broker.NS, "%s#%s" % (asked, tok)))
                ans = ctx["answer"] = s.piece(st, ctx, aid, me, on, mapping, mid, prid, args if tok is None else dict(args, **{nxt["arg"]: tok}), person, grant, cause, item, held)
                sent, tok = tok, language_mapping.next_token(mapping, ans) if ans is not None else None
                if "last" in nxt and ans is not None: reached = values.last_value(mapping, ans) or reached
                # a full piece whose last value is the one it went on from: it cannot advance, so it is refused, not looped
                if tok is not None and tok == sent and "last" in nxt:
                    raise outcomes.Refused("next.last stalled: the piece sent %r and ended on the same value (more items share it than one piece carries)" % tok[:80])
                mark(prid, tok or "")
                if not tok: break
            # next.resume: with more left the next slot goes on from what is kept; at the end it starts again, or, with next.last, goes on
            # after the newest value read
            if keep: kept(prid, tok or (reached if "last" in nxt else None) or ""); return
            if not tok: return
            raise outcomes.Failed("the answer has more pieces than the mapping's next.limit (%d)" % lim)
        off = int(cur) if isinstance(cur, str) and cur.isdigit() else 0
        for _ in range(lim):
            prid = rid if off == 0 else str(uuid.uuid5(connections_broker.NS, "%s@%d" % (asked, off)))
            ans = ctx["answer"] = s.piece(st, ctx, aid, me, on, mapping, mid, prid, dict(args, **{nxt["offset"]: off}), person, grant, cause, item, held)
            more, n = language_mapping.more_of(mapping, ans) if ans is not None else (False, 0)
            off += n; more = more and n > 0
            mark(prid, str(off) if more else "")
            if not more: break
        # next.resume: the end of the list (start again), or the offset the next slot goes on from
        if keep: kept(prid, str(off) if more else ""); return
        if not more: return
        raise outcomes.Failed("the answer has more pieces than the mapping's next.limit (%d); the offset reached is %d" % (lim, off))

    def piece(s, st, ctx, aid, me, on, mapping, mid, rid, args, person, grant, cause, item, held=None):
        """One request out, and its answer mapped once -> the answer, also when this request was mapped before (then nothing is written).
        The answer fact goes on the work item, the worker's own node, never on `on`."""
        req = {"v": 1, "request_id": rid, "connection": st["connection"], "call": st["call"], "args": args, "as": person,
               # the chain stays in the core
               "run_as": me, "cause": {k: v for k, v in cause.items() if k != "chain"}, "sent_at": clock.now_text()}
        if grant: req["grant"] = grant
        why = check.check_request(req)
        if why: raise outcomes.Refused("the request does not fit broker.v1: %s" % why)
        # Read again right before each send, of each piece and each retry: a Grant ended or revoked meanwhile signs nothing more, and run_as
        # must still change the item's node.
        def still():
            if grant: s.check_grant(person, st["connection"], st["call"], me)
            if held:
                n = records_nodes.node_or_none(me, held)
                if not n or not n.get("can_change"): raise outcomes.Refused("run_as may not change the node the item works on: nothing is sent")
        runs_steps.patient(still); ans = connections_broker.broker_call(req)
        for _ in range(loading.LIMS["request_retries"]):   # failed: tried again with the same id; the broker keeps no failed answer
            if ans["status"] != "failed": break
            time.sleep(min(int(ans.get("retry_after") or 2), 5)); runs_steps.patient(still); ans = connections_broker.broker_call(dict(req, sent_at=clock.now_text()))
        fact = {"kind": "answer", "request_id": rid, "connection": st["connection"], "call": st["call"], "status": ans["status"]}
        if ans["status"] != "ok":
            fact["reason"] = str(ans.get("reason"))[:500]; loading.record(s.wid, item, fact, cause)
            # failure.reason: the service's own words
            if isinstance(ans.get("reason"), str) and ans["reason"]: ctx["_outside_reason"] = fact["reason"]
            raise (outcomes.Failed if ans["status"] == "failed" else outcomes.Refused)("broker: %s.%s: %s" % (st["connection"], st["call"], fact["reason"]))
        if runs_steps.patient(lambda: s.answered(item, rid)):
            return ans.get("answer")   # this request was mapped before: a repeat writes nothing
        if mapping: s.write_mapping(ctx, me, mapping, mid, rid, st["connection"], ans.get("answer"), fact, cause, item, person, on, args, aid)
        else: fact["written"] = 0; loading.record(s.wid, item, fact, cause)
        return ans.get("answer")
