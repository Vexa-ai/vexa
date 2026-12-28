"""Steps that copy sealed records and check the copies."""

import json
import time

from core.api.language import check
from core.api.language import forms
from core.api.language import values
from core.api.records import keys as records_keys
from core.api.records import kinds as records_kinds
from core.api.records import nodes as records_nodes
from core.api.records import writers
from core.api.request import errors
from core.api.runs import outcomes
from core.api.runs import state as runs_state
from core.api.runs import step_kinds as runs_steps

class SealedSteps:

    # Sealed automations: snapshot, put_copies, verify. No kind, key or field of anything they copy is named here. A sealed automation has a
    # snapshot or put_copies step, and only snapshot, put_copies and verify steps. Its identity (identity_of(operator, automation), as for
    # any) is made by the worker as that identity itself, so it alone has change on its node: nobody can join it or grant on it, and the API
    # refuses any signed token that names it (writers.sealed_identity). A copy counts only when such an identity wrote it and it was never
    # edited. A node handed to such an identity (every other change on it ended, and out of every collection) is then written by put_copies
    # alone. These steps read another node's body text, hash it, and write several nodes all or none, which no other step does.
    def sealed(s, aid, me, cause):
        """None when run_as is this sealed automation's self-held identity (made here when missing), else why."""
        # Its owner link to its automation (it ends when its automation has ended) needs sight of the automation. Nobody can grant sight to
        # a node that does not exist yet, so the identity is made alone when it sees nothing, and tied once it sees its automation, by the
        # operator's grant.
        n = records_nodes.node_or_none(me, me)
        if not n:
            ops = [{"op": "node", "id": me, "body": {"kind": "Identity", "automation": aid, "sealed": True}}]
            if records_nodes.node_or_none(me, aid): ops.append({"op": "link", "src": me, "dst": aid, "kind": 6})
            try: runs_steps.act(me, ops, cause)
            except errors.Fail as f:
                if f.status >= 500: raise
            n = records_nodes.node_or_none(me, me)
        if not n or n.get("by") != me or n.get("rev") != 1:
            return "a sealed automation's identity is self-held, made by the worker as itself; this one is not (an identity the operator made never runs one)"
        b = records_nodes.body_of(n)
        if b.get("kind") != "Identity" or b.get("automation") != aid or b.get("sealed") is not True:
            return "a sealed automation's identity is self-held and names its automation; this one does not"
        if runs_state.changers(n) != {me}: return "a sealed automation's identity is self-held: others have change on it"
        if writers.joined_into(me, me): return "a sealed automation's identity is self-held: someone joined it"
        if not any(str(l.get("id")) == str(aid) and l.get("dir") == "out" and records_kinds.kind_of(l.get("kind")) == records_kinds.kind_of(6)
                   for l in n.get("links") or []) and records_nodes.node_or_none(me, aid):
            try: runs_steps.act(me, [{"op": "link", "src": me, "dst": aid, "kind": 6}], cause)   # tied once it sees its automation
            except errors.Fail as f:
                if f.status >= 500: raise
        return None

    def self_held(s, w):
        """True when w is the self-held identity of a sealed automation in force: its own node, made by itself, at revision 1, {kind:
        Identity, sealed: true, automation}; w is identity_of(operator, that automation); and that automation is loaded, sealed, with run_as
        w. An automation not loaded here makes the list be read again, at most once a minute for each."""
        n = records_nodes.node_or_none(w, w) if isinstance(w, str) and forms.UUID.match(w) else None
        b = records_nodes.body_of(n) if n else {}
        aid = b.get("automation")
        if not (n and n.get("by") == w and n.get("rev") == 1 and b.get("kind") == "Identity" and b.get("sealed") is True
                and isinstance(aid, str) and forms.UUID.match(aid) and writers.identity_of(s.op, aid) == w): return False
        if aid not in s.autos:
            miss = getattr(s, "_misses", None) or {}; s._misses = miss
            if time.monotonic() - miss.get(aid, -1e9) < 60: return False
            s.load()
            if aid not in s.autos:
                if len(miss) > 1000: miss.clear()
                miss[aid] = time.monotonic(); return False
        a = s.autos[aid]
        return check.is_sealed(records_nodes.body_of(a)) and records_nodes.body_of(a).get("run_as") == w

    def items_of(s, me, st, ctx):
        """-> (the list node's id, its body, the list): st.list {of, field}, read as run_as."""
        lid = runs_steps.resolve(st["list"]["of"], ctx, s.op); n = records_nodes.node_or_none(me, lid)
        if not n: raise outcomes.Refused("run_as may not see the list's node")
        b = records_nodes.body_of(n); xs = b.get(st["list"]["field"])
        if not isinstance(xs, list) or not 1 <= len(xs) <= 200 or not all(isinstance(x, dict) for x in xs):
            raise outcomes.Refused("the list field is 1 to 200 objects")
        return lid, b, xs

    def copy_of(s, me, cid):
        """-> (body text, its object): a copy that a snapshot wrote (by the self-held identity of a sealed automation, at revision 1) whose
        sha256 is its body's, read as run_as; else Refused."""
        c = records_nodes.node_or_none(me, cid, ["none"]) if isinstance(cid, str) and forms.UUID.match(cid) else None
        if not c or c.get("rev") != 1 or not s.self_held(c.get("by")): raise outcomes.Refused("a copy is not one a sealed automation wrote, never edited (rev 1)")
        cb = records_nodes.body_of(c); t = cb.get("body")
        if not isinstance(t, str) or cb.get("sha256") != runs_state.sha(t): raise outcomes.Refused("a copy's sha256 is not its body's")
        try: o = json.loads(t)
        except ValueError: o = None
        if not isinstance(o, dict) or not isinstance(o.get("kind"), str): raise outcomes.Refused("a copy's body is not a node body with a kind")
        return t, o

    def report_op(s, st, ctx, body, cause):
        return [{"op": "fact", "node": runs_steps.resolve(st["report"], ctx, s.op), "body": body, "source": "automation:%s" % cause["automation"]}] if "report" in st else []

    def report_alone(s, me, st, ctx, body, cause):
        ops = s.report_op(st, ctx, body, cause)
        if ops: runs_steps.act(me, ops, cause)

    def snapshot(s, st, ctx, ab, aid, item, cause):
        """snapshot {list, kind, index_kind, key, in, carry?, report?}: one copy per item {kind, from, name, sha256, body} at <key>/<name>,
        and an index {kind: index_kind, from, items, hash, carried fields} at key, written by run_as, filed in `in`, all in one write."""
        me = ab["run_as"]
        try:
            ok, key = values.key_value(st["key"], ctx)
            if not ok or not isinstance(key, str) or not forms.KEY.match(key): raise outcomes.Refused("the key is missing or is not a key")
            coll = runs_steps.resolve(st["in"], ctx, s.op); lid, lb, xs = s.items_of(me, st, ctx)
            names = [x.get("name") for x in xs]
            if not all(isinstance(k, str) and forms.NAME_IN.match(k) for k in names) or len(set(names)) != len(names):
                raise outcomes.Refused("each list item has its own name")
            ops, out = [], []
            for i, x in enumerate(xs):
                src = x.get("node")
                n = records_nodes.node_or_none(me, src) if isinstance(src, str) and forms.UUID.match(src) else None
                if not n: raise outcomes.Refused("run_as may not see the node of %s" % json.dumps(x["name"])[:140])
                t = records_nodes.text_of(n); h = runs_state.sha(t); ck = "%s/%s" % (key, x["name"])
                if len(ck) > 200: raise outcomes.Refused("the copy key of %s is over 200 characters" % json.dumps(x["name"])[:140])
                ops += [{"op": "node", "key": ck, "body": {"kind": st["kind"], "from": src, "name": x["name"], "sha256": h, "body": t}, "as": "c%d" % i},
                        {"op": "link", "src": "c%d" % i, "dst": coll, "kind": "in"}]
                e = {k: v for k, v in x.items() if k not in ("name", "node", "sha256") and (v is None or isinstance(v, (str, int, float, bool)))}
                e.update(name=x["name"], node=records_keys.key_id(me, ck), sha256=h); out.append(e)
            ib = {k: lb[k] for k in st.get("carry") or [] if k in lb}
            ib.update(kind=st["index_kind"], items=out, hash=runs_state.sha(json.dumps(out, separators=(",", ":"), sort_keys=True)))
            ib["from"] = lid
            iid = records_keys.key_id(me, key)
            ops += [{"op": "node", "key": key, "body": ib, "as": "i"}, {"op": "link", "src": "i", "dst": coll, "kind": "in"}]
            ops += s.report_op(st, ctx, {"kind": "snapshot", "index": iid, "count": len(out)}, cause)
            r = runs_steps.act(me, ops, cause)
            if r and r[0].get("existing"): raise outcomes.Refused("a node at this key exists: a snapshot is never written twice")
        except outcomes.Refused as e:
            s.report_alone(me, st, ctx, {"kind": "snapshot_refused", "reason": outcomes.reason_word(str(e), "refused")}, cause); raise

    def one_put(s, me, aid, cid, t, o, nid):
        """The ops that put copy cid (body text t, object o) onto nid; None when it is there already from this copy; else Refused."""
        if nid == me: raise outcomes.Refused("a sealed automation never writes its own identity")
        n = records_nodes.node_or_none(me, nid, ["put"])
        if not n: raise outcomes.Refused("run_as may not see the target node")
        if not n.get("can_change"): raise outcomes.Refused("run_as may not change the target node")
        if runs_state.changers(n) != {me}: raise outcomes.Refused("the target's change is not only run_as's: it is handed over first")
        if n.get("filed_in"): raise outcomes.Refused("the target is in a collection, whose holders would change it too: it leaves it first")
        cur = records_nodes.text_of(n)
        if records_nodes.body_of(n).get("kind") != o["kind"]: raise outcomes.Refused("a copy never alters a node's kind")
        last = next((f["body"] for f in n.get("facts") or [] if isinstance(f.get("body"), dict) and f["body"].get("kind") == "put"
                     and f.get("by") == me and str(f.get("source", "")).startswith("automation:")), None)
        if last is not None:   # drift: the body is not the bytes last put there (their sha256 is on the fact)
            if runs_state.sha(cur) != last.get("sha256"): raise outcomes.Refused("drift: the target's body is not what was last put there: nothing written")
            if last.get("copy") == cid: return None
        f = {"op": "fact", "node": nid, "source": "automation:%s" % aid,
             "body": {"kind": "put", "copy": cid, "sha256": runs_state.sha(t), "from_rev": n["rev"], "to_rev": n["rev"] + 1}}
        tie = [{"op": "link", "src": nid, "dst": me, "kind": 6}] if last is None else []   # the first put
        if cur == t: f["body"]["to_rev"] = n["rev"]; return [f] + tie
        return [{"op": "edit", "id": nid, "rev": n["rev"], "body": t}, f] + tie

    def put_copies(s, st, ctx, ab, aid, item, cause):
        """put_copies {list, report?}: every item {node: copy, target} at once, in one write with the report, or nothing."""
        me = ab["run_as"]
        try:
            _, _, xs = s.items_of(me, st, ctx)
            ts = [x.get("target") for x in xs]
            if not all(isinstance(t, str) and forms.UUID.match(t) for t in ts): raise outcomes.Refused("a list item names no target")
            if len(set(ts)) != len(ts): raise outcomes.Refused("two list items name the same target")
            ops = []
            for x, nid in zip(xs, ts, strict=False):
                t, o = s.copy_of(me, x.get("node")); ops += s.one_put(me, aid, x["node"], t, o, nid) or []
        except outcomes.Refused as e:
            s.report_alone(me, st, ctx, {"kind": "put_refused", "reason": outcomes.reason_word(str(e), "refused")}, cause); raise
        ops += s.report_op(st, ctx, {"kind": "put_report", "count": len(xs), "written": sum(1 for o in ops if o["op"] == "edit")}, cause)
        if ops: runs_steps.act(me, ops, cause)

    def verify(s, st, ctx, ab, aid, item, cause):
        """verify {list, report}: each item's target body against its copy's sha256, read as run_as; one fact says the result."""
        me = ab["run_as"]; _, _, xs = s.items_of(me, st, ctx); bad = []
        for x in xs:
            try: t, _o = s.copy_of(me, x.get("node"))
            except outcomes.Refused: bad.append(str(x.get("name"))); continue
            n = records_nodes.node_or_none(me, x.get("target"), ["none"]) if isinstance(x.get("target"), str) and forms.UUID.match(x["target"]) else None
            if not n or runs_state.sha(records_nodes.text_of(n)) != runs_state.sha(t): bad.append(str(x.get("name")))
        f = {"kind": "verified", "count": len(xs)} if not bad else {"kind": "drift", "names": bad[:50], "count": len(bad)}
        runs_steps.act(me, [{"op": "fact", "node": runs_steps.resolve(st["report"], ctx, s.op), "body": f, "source": "automation:%s" % aid}], cause)
