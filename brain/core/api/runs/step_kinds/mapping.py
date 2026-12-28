"""Steps that map a service's answer onto records."""

import json
import time
import uuid

from core.api.connections import broker as connections_broker
from core.api.language import automation_limits
from core.api.language import check
from core.api.language import clock
from core.api.language import forms
from core.api.language import mapping as language_mapping
from core.api.language import paths
from core.api.language import pipeline as language_steps
from core.api.language import values
from core.api.records import kinds as records_kinds
from core.api.records import nodes as records_nodes
from core.api.request import context
from core.api.request import errors
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import rows
from core.api.runs import state as runs_state
from core.api.runs.step_kinds import step_values
from core.api.runs import step_kinds as runs_steps

def same_values(a, b):
    """whether two JSON values are the same, exactly: true is not 1, and the order of an object's keys says nothing"""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


class MappingSteps:

    def mapping_of(s, st, ctx):
        """The step's Mapping -> (its id, its body): a revision the operator wrote, valid by the contract, within the run's limits."""
        mid = runs_steps.resolve(st["mapping"], ctx, s.op); m = s.declared(mid)
        if not m or check.check_mapping(records_nodes.body_of(m)): raise outcomes.Refused("the mapping is not a valid operator mapping")
        mapping = records_nodes.body_of(m)
        why = automation_limits.mapping_within(mapping, ctx["lim"])
        if why: raise outcomes.Refused("limits: the mapping %s" % why)
        if mapping["node"]["match"] == "kind": raise outcomes.Refused("a mapping may not put an outside id in kind")
        return mid, mapping

    def map_hook(s, i, st, ctx, ab, aid, item, cause):
        """map: a Mapping applied to the value at `from` in the broker's hook fact, as piece() applies one to a request's answer (the same
        converters, max_items and skipped), with nothing sent outside. The connection is the one in the hook fact's source,
        broker:<connection>. The request id is a uuid5 of (the automation, the hook fact, the step), so the same hook maps once: the result
        is an answer fact (call map) on the work item, and a repeat finds it and writes nothing. Every write carries the run's cause: the
        automation and the hook fact's id (event)."""
        me = ab["run_as"]; tr = ab.get("trigger") or {}
        if not (tr.get("on") == "fact" and tr.get("fact_kind") == "hook"): raise outcomes.Refused("a map step runs only on the broker's hook fact")
        src = str(ctx.get("fact_source") or "")
        conn = src[7:] if src.startswith("broker:") else ""
        if not forms.NAME.match(conn): raise outcomes.Refused("the hook fact names no broker connection in its source")
        ev = ((ctx.get("item_body") or {}).get("input") or {}).get("event")
        if not forms.is_int(ev) or ev < 1: raise outcomes.Refused("the work item names no hook fact")
        mid, mapping = s.mapping_of(st, ctx)
        for k in ("next", "cursor", "per_person"):
            if k in mapping: raise outcomes.Refused("a map step's mapping has no %s: no request ran, nothing pages, no person" % k)
        rid = str(uuid.uuid5(connections_broker.NS, "map/%s/%s/%d" % (aid, ev, i)))
        # mapped before: nothing again; a failed answer is done again
        if s.answered(item, rid): return
        ok, val = values.value(st["from"], ctx)
        if not ok: val = None   # nothing at `from`: no item carries a key, so nothing is written
        cause = s.wrote(ctx, cause, aid, ctx.get("node") or aid, ["map", mid, ev])
        fact = {"kind": "answer", "request_id": rid, "connection": conn, "call": "map", "status": "ok"}
        s.write_mapping(ctx, me, mapping, mid, rid, conn, val, fact, cause, item)

    def write_mapping(s, ctx, me, mapping, mid, rid, conn, val, fact, cause, item, person=None, on=None, args=None, aid=None):
        """One Mapping, whatever its input: a hook fact's value (map_hook) or a request's answer (piece). Each item lands at node.key (a
        keyed create), else at <connection>:<match>[:<person>]:<key>, filed in node.in (for a Person's Collection, with its checks in the
        create's own transaction). Every write is act(run_as) with the run's cause.

        write facts: one mapped fact per item, under the connection's source, and none when the newest one of this mapping on the node says
        the same: `written` counts only what was new. write fields: one edit of the node's body per item at the
        revision read; run_as must see the node and may change it, and it must be of node.kind. A 409 is read and tried once more, then
        refused. The kind and the match field are never set; a null or missing value writes no field; the rules once and newer skip a field,
        they do not refuse.

        nodes: after an item's own node, each of its extra nodes (write_extras). At the end come the answer fact on the work item (written,
        and skipped_older for write fields) and, for a request's cursor, the cursor fact on the automation. Reasons about extra nodes carry
        counts and status only."""
        dflt = loading.LIMS["mapping_items_default"]; cap = mapping.get("max_items", dflt); fields_mode = mapping.get("write", "facts") == "fields"
        cursor, items, _over = (language_mapping.apply_fields if fields_mode else language_mapping.apply_mapping)(mapping, val, dflt, clock.clock_of(ctx))
        if mapping.get("next"):   # a piece never writes silently fewer rows than it held
            held = language_mapping.held_of(mapping, val)
            if held > cap:   # more than max_items would drop rows silently
                fact.update(status="failed", reason="the answer held %d items, more than the mapping's max_items %d: ask for fewer per piece" % (held, cap), written=0)
                loading.record(s.wid, item, fact, cause); raise outcomes.Failed("mapping: " + fact["reason"])
            if len(items) < min(held, cap):
                fact.update(status="failed", reason="the answer held %d items and %d carry the key %s: nothing of this piece is written" % (held, len(items), mapping["key"]), written=0)
                loading.record(s.wid, item, fact, cause); raise outcomes.Failed("mapping: " + fact["reason"])
        n = mapping["node"]; pre = None
        def filed(t):   # node.in, or an extra node's target -> (its Collection, pre or None)
            # an account target: its checks run in the create's own transaction
            if language_steps.is_account(t): return s.account_in(t, ctx, me)
            return runs_steps.resolve(t, ctx, s.op), None
        coll, pre = filed(n["in"])
        space = runs_steps.resolve(n["key"]["space"], ctx, s.op) if "key" in n else None
        per = mapping.get("per_person") is True
        if per and not (isinstance(person, str) and forms.UUID.match(person)): raise outcomes.Refused("a per_person mapping takes only a request made as a person")
        extras = []   # (entry, its Collection, its pre) per extra node, resolved once
        for e in mapping.get("nodes") or []:
            extras.append((e,) + tuple(filed(e["target"])))
        about_kind = None
        if any("about" in e for e, _, _ in extras):
            try: about_kind = records_kinds.kind_named("about")
            except errors.Fail as f:
                errors.raise_busy(f)
                about_kind = None   # no such link kind: every about link is skipped and counted
        xbad, xabout = [0], [0]   # extra nodes the core refused (400); about links skipped
        def place(key, body):   # where the item lands: a keyed create, or <connection>:<match>[:<person>]:<key>
            if space: return {"op": "node", "key": "%s:%s" % (n["key"]["prefix"], key), "space": space, "body": body, "as": "n"}
            return {"op": "node", "key": step_values.mapped_key(conn, n["match"], person if per else None, key), "body": body, "as": "n"}
        # A 503 from the core means busy, and that write was rolled back: a statement past its time bound, or a deadlock with another write.
        # One item's write is tried again, at most busy_retries times with a growing pause, and at most busy_retries_piece times in one
        # piece (Limits record), so a piece never outlasts its lease. Any other answer stops the piece. It is safe: a 503 wrote nothing, the
        # node is keyed and so found again, and a fact this request already wrote is skipped.
        tries = [0]
        def act503(ops, pre=None):
            n503, piece503 = loading.LIMS["busy_retries"], loading.LIMS["busy_retries_piece"]
            for k in range(n503 + 1):
                try: return runs_steps.act(me, ops, cause, pre)
                except errors.Fail as f:
                    if f.status != 503 or k == n503 or tries[0] >= piece503: raise
                    tries[0] += 1; time.sleep(1.5 * (k + 1))
        rules = mapping.get("rules") or {}
        def body_for(b0, fields, ats):   # write fields: the body with the fields that once and newer let through
            b, old = dict(b0), 0
            for f, v in fields.items():
                r = rules.get(f) or {}
                if r.get("once") and b0.get(f) is not None: continue   # once: a held value stays
                if "newer" in r:
                    t, was = ats.get(f), b0.get(r["newer"])
                    if t is None or (was is not None and clock.epoch(was) is None): continue   # no time to compare: the field is left out
                    if was is not None and clock.epoch(t) <= clock.epoch(was): old += 1; continue
                    b[r["newer"]] = t
                b[f] = v
            return b, old
        written = older = same = 0; base = getattr(context.LOCAL, "applied", 0)   # a mapping adds to `wrote` what its answer fact says it wrote
        bad = []   # items the core refused as bad (400): named, never silent
        try:
            for it in items:
                xok = True   # the item reached its own node (a 400 did not), so its extra nodes follow
                for _ in (0,):   # the item's own node; a continue leaves it
                    key, fields, skipped = it[:3]
                    # The worker's own fields: who the request ran as, the node it ran on, and the request's own carried arguments; never
                    # the answer.
                    if per:
                        fields = dict(fields, person=person, on=on)
                        fields.update({k: (args or {})[k] for k in mapping.get("carry", []) if isinstance((args or {}).get(k), (str, int, float, bool))})
                    fresh = {"kind": n["kind"], n["match"]: key}
                    if fields_mode:
                        # kind and the match field are never set by fields
                        fields = {f: v for f, v in fields.items() if f not in ("kind", n["match"])}
                        b, _ = body_for(fresh, fields, it[3])
                        if b == fresh: continue   # every field left out: nothing written, not counted
                    else: b = fresh
                    try: r = act503([place(key, b), {"op": "link", "src": "n", "dst": coll, "kind": "in"}], pre)
                    except errors.Fail as f:
                        # A 400 is about this item's own content: it is counted in the answer fact and the piece goes on, so one item never
                        # loses the rest. Any other answer stops the piece. The item's key and the core's words stay out of the run: they
                        # may quote an outside service's id or a value.
                        if f.status != 400: raise
                        xok = False; bad.append(f.status); continue
                    nid = r[0]["id"]
                    if fields_mode:
                        if not r[0].get("existing"): written += 1; continue
                        for k in (0, 1):   # one edit at the revision read; a 409 is read and tried once more
                            got = runs_steps.patient(lambda nid=nid: records_nodes.node_or_none(me, nid))
                            if not got: raise outcomes.Refused("run_as may not see the node at the item's key")
                            if not got.get("can_change"): raise outcomes.Refused("run_as may not change the node at the item's key")
                            b0 = records_nodes.body_of(got)
                            if b0.get("kind") != n["kind"]: raise outcomes.Refused("the node at the item's key is not a %s" % n["kind"])
                            b, old = body_for(b0, fields, it[3])
                            if b == b0: older += old; break
                            try: runs_steps.act(me, [{"op": "edit", "id": nid, "rev": got["rev"], "body": b}], cause)
                            except errors.Fail as f:
                                if not outcomes.stale(f): raise
                                if k: raise outcomes.Refused(outcomes.STALE) from f
                                runs_state.bump("retried"); continue
                            written += 1; older += old; break
                        continue
                    if r[0].get("existing"):
                        got = runs_steps.patient(lambda nid=nid: records_nodes.node_or_none(me, nid, ["mapped"]))
                        held = [f for f in (got or {}).get("facts", []) if isinstance(f.get("body"), dict)]   # newest first
                        if any(f["body"].get("request_id") == rid for f in held):   # a node this request already mapped holds its fact
                            written += 1; continue
                        last = next((f["body"] for f in held if f.get("source") == "broker:%s" % conn and f["body"].get("mapping") == mid), None)
                        if last is not None and same_values(last.get("fields"), fields) and same_values(last.get("skipped") or [], skipped or []):
                            same += 1; continue   # the node says this already: a poll that brings nothing new writes nothing
                    mf = {"kind": "mapped", "mapping": mid, "request_id": rid, "fields": fields}
                    if skipped: mf["skipped"] = skipped
                    act503([{"op": "fact", "node": nid, "body": mf, "source": "broker:%s" % conn}]); written += 1
                if xok and extras: s.write_extras(ctx, me, cause, it, space, extras, about_kind, act503, xbad, xabout, person if per else None)
        except errors.Fail as f:
            fact.update(status="failed", reason="the mapping stopped after %d of %d items (the core answered %d)" % (written, len(items), f.status), written=written)
            loading.record(s.wid, item, fact, cause); raise outcomes.Failed("mapping: " + fact["reason"]) from f
        if bad:   # counted in the fact's reason: the contract allows an answer fact no other key for it
            fact["reason"] = "the core refused %d of %d items (400)" % (len(bad), len(items))
            if not written and not same:   # every item refused: the mapping itself is wrong, never a quiet success
                fact.update(status="failed", reason="the core refused all %d items (400)" % len(bad), written=0)
                loading.record(s.wid, item, fact, cause); raise outcomes.Failed("mapping: " + fact["reason"])
        if xbad[0] or xabout[0]:   # what the extra nodes missed, as counts only (no key, no value)
            fact["reason"] = ((fact.get("reason") + "; ") if fact.get("reason") else "") + "extra nodes: %d refused (400), %d about links skipped (no target run_as sees)" % (xbad[0], xabout[0])
        if cursor is not None: loading.record(s.wid, aid, {"kind": "cursor", "mapping": mid, "request_id": rid, "value": cursor}, cause)
        fact["written"] = written
        if fields_mode: fact["skipped_older"] = older
        loading.record(s.wid, item, fact, cause)
        context.LOCAL.applied = base + written   # the mapping's writes, as `written` counts them, not its nodes and links

    def write_extras(s, ctx, me, cause, it, space, extras, about_kind, act503, xbad, xabout, owner=None):
        """One item's extra nodes, after its own node. Each is a keyed create in the space of node.key at <prefix>[:<person>]:<the item's
        key> (the person of a per_person mapping), so a repeat finds the same node. It is filed in its Collection, and its body is {kind}
        and its own fields. One that is there already gets one edit of its fields at the revision read (a 409 is read and tried once more,
        then refused), as run_as, which must see it and may change it; it must be of its kind and filed in this run's target. A null or
        missing value writes no field.

        Then its about link, to the keyed target resolved as run_as with `answer` the item. A target that run_as does not see, or that does
        not resolve, is skipped and counted (xabout), not refused. A 400 on the create is counted (xbad) and the piece goes on. Nothing here
        names a key or a value in a reason."""
        key, x = it[0], it[4]   # x: {nodes: each extra node's own fields, item}, from apply_mapping
        for (e, xcoll, xpre), fields in zip(extras, x["nodes"], strict=False):
            fields = {f: v for f, v in fields.items() if f != "kind"}
            if not fields: continue   # every field left out: nothing written, as for the item's own node under write fields
            fresh = dict(fields, kind=e["kind"])
            try: r = act503([{"op": "node", "key": step_values.extra_key(e["key"]["prefix"], owner, key), "space": space, "body": fresh, "as": "x"},
                             {"op": "link", "src": "x", "dst": xcoll, "kind": "in"}], xpre)
            except errors.Fail as f:
                if f.status != 400: raise
                xbad[0] += 1; continue
            xid = r[0]["id"]
            if r[0].get("existing") and fields:
                for k in (0, 1):   # one edit at the revision read; a 409 is read and tried once more
                    got = runs_steps.patient(lambda xid=xid: records_nodes.node_or_none(me, xid))
                    if not got: raise outcomes.Refused("run_as may not see an extra node at the item's key")
                    if not got.get("can_change"): raise outcomes.Refused("run_as may not change an extra node at the item's key")
                    b0 = records_nodes.body_of(got)
                    if b0.get("kind") != e["kind"]: raise outcomes.Refused("an extra node at the item's key is not a %s" % e["kind"])
                    if not s.linked(me, xid, xcoll, "in"):   # no edit of a node that is not filed in this run's target
                        raise outcomes.Refused("an extra node at the item's key is not filed in this run's target")
                    b = dict(b0, **fields)
                    if b == b0: break
                    try: runs_steps.act(me, [{"op": "edit", "id": xid, "rev": got["rev"], "body": b}], cause)
                    except errors.Fail as f:
                        if not outcomes.stale(f): raise
                        if k: raise outcomes.Refused(outcomes.STALE) from f
                        runs_state.bump("retried"); continue
                    break
            if "about" not in e: continue
            tid = None
            if about_kind is not None:
                try: tid = runs_steps.patient(lambda e=e, x=x: runs_steps.resolve(e["about"], dict(ctx, answer=x["item"], run_as=me), s.op))
                except outcomes.Refused: tid = None
            if tid is None or not runs_steps.patient(lambda tid=tid: records_nodes.node_or_none(me, tid)): xabout[0] += 1; continue
            try: runs_steps.act(me, [{"op": "link", "src": xid, "dst": tid, "kind": about_kind}], cause)
            except errors.Fail as f:
                if f.status == 409 and s.linked(me, xid, tid, about_kind): continue   # linked before: the same link writes nothing again
                if f.status in (400, 403, 404, 409): xabout[0] += 1; continue
                raise

    def kept_cursor(s, aid, mid, node):
        """next.resume: the cursor fact the worker kept on the automation for this for_each node and mapping, in one read. Its kind names
        both (resume_kind), so it is read by its key in run_kept, however many other nodes' slots came between."""
        try:
            f = rows.kept_at(s.wid, str(aid), outcomes.resume_kind(node, mid))
        except errors.Fail as x:
            errors.raise_busy(x)   # not read now is not "none kept", which would start from the first piece again
            return None
        return f if f and isinstance(f["body"], dict) and f["body"].get("mapping") == mid and f["body"].get("node") == node else None

    def named_call(s, st, ctx):
        """A request's connection and call copied from the for_each node, checked as literal ones would be."""
        if not (values.is_copy(st["connection"]) or values.is_copy(st["call"])): return st
        okc, conn = values.value(st["connection"], ctx); okk, call = values.value(st["call"], ctx)
        if not (okc and okk and isinstance(conn, str) and forms.NAME.match(conn) and isinstance(call, str) and forms.NAME.fullmatch(call)):
            raise outcomes.Refused("the connection or call named by the node is missing or not a name")
        if forms.NOSEND.search(call): raise outcomes.Refused("no call named send")
        return dict(st, connection=conn, call=call)

    def cursor_pieces(s, mapping, cur, lim, send, mark, kept):
        """next.cursor: the pieces, each sent with the value the mapping's expression gave over the one before. Null, false or "" ends the
        list. An expression that did not compute is refused, never read as the end, and so is a cursor equal to the one sent, which cannot
        advance. kept (next.resume) is called once, at the last piece, with the cursor when more is left, or with keep's value at the end."""
        nxt = mapping["next"]; tok = cur if isinstance(cur, str) and cur else None
        def read(what, ans, sent):
            v = language_mapping.next_cursor(mapping, ans, sent, what)
            if v is paths.MISSING: raise outcomes.Refused("next.%s did not compute" % what)
            return v
        for _ in range(lim):
            sent = tok; arg = {}
            if sent is not None:
                if nxt.get("as") == "int" and values.whole(sent) is None: raise outcomes.Refused("next.cursor is not a whole number")
                arg = {nxt["arg"]: values.whole(sent) if nxt.get("as") == "int" else sent}
            prid, ans = send(sent, arg)
            tok = read("cursor", ans, sent)
            if tok is not None and tok == sent: raise outcomes.Refused("next.cursor stalled: the piece named the cursor it was sent")
            mark(prid, tok or "")
            if tok is None: break
        if kept: kept(prid, tok or ("keep" in nxt and read("keep", ans, sent)) or "")
        elif tok is not None: raise outcomes.Failed("the answer has more pieces than the mapping's next.limit (%d)" % lim)
