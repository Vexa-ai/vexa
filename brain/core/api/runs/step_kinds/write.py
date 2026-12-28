"""The steps that write records: make one, act on one, fetch a page into one, set a field."""



from core.api.connections import broker as connections_broker
from core.api.language import automation_limits
from core.api.language import clock
from core.api.language import pipeline as language_steps
from core.api.language import values
from core.api.records import nodes as records_nodes
from core.api.request import errors
from core.api.runs import chain as runs_chain
from core.api.runs import fan_out
from core.api.runs import loading
from core.api.runs import open_web
from core.api.runs import outcomes
from core.api.runs import repeat
from core.api.runs.step_kinds import step_values
from core.api.runs import step_kinds as runs_steps


class WriteSteps:
    """Each write is the automation identity's own, carries the run's cause, and is counted for its chain."""

    def create(s, st, ctx, ab, me, aid, cause):
        """Writes one new record and files it; ctx["_made"] is its id"""
        pre = None
        # the Collection is worked out and checked, never read from a field
        if language_steps.is_account(st["in"]): dst, pre = s.account_in(st["in"], ctx, me, ab)
        else: dst = runs_steps.resolve(st["in"], ctx, s.op)
        if values.is_keyed(st["key"]):   # in a group's key space; the core refuses a run_as outside the group
            ok, v = values.value(st["key"]["key"], ctx)
            if not ok or not isinstance(v, (str, int)) or isinstance(v, bool) or not str(v): raise outcomes.Refused("the key's path is missing")
            node = {"op": "node", "key": "%s:%s" % (st["key"]["prefix"], v), "space": runs_steps.resolve(st["key"]["space"], ctx, s.op)}
            kv = runs_chain.stable(ctx["_raw"]["key"].get("key"), v, ctx)
        else:
            ok, k = values.key_value(st["key"], ctx)
            if not ok or not isinstance(k, (str, int)) or isinstance(k, bool): raise outcomes.Refused("the key's path is missing")
            node = {"op": "node", "key": "%s" % k}
            kv = runs_chain.stable(ctx["_raw"].get("key"), k, ctx)
        also = [{"op": "link", "src": "n", "dst": runs_steps.resolve(st["also_in"], ctx, s.op), "kind": "in"}] if "also_in" in st else []
        # the same key again: the core answers existing and writes nothing
        r = runs_steps.act(me, [dict(node, body=step_values.fill(st["body"], ctx), **{"as": "n"}),
                 {"op": "link", "src": "n", "dst": dst, "kind": "in"}] + also, s.wrote(ctx, cause, aid, dst, ["create", kv]), pre)
        ctx["_made"] = (r[0] or {}).get("id") if isinstance(r, list) and r else None

    def act_out(s, i, st, ctx, ab, aid, item, cause):
        ctx["_raw"], ctx["_step"] = st, ("on_fail:%d" % (i - 100) if ctx.get("_on_fail") else i)   # the step as written, and its own index
        # {new: "uuid"}: a uuid5 of (item, step, name), the same when the item runs again
        st = values.bind_new(st, connections_broker.NS, item + repeat.tag(ctx), i)
        me = ab["run_as"]; a = st["action"]
        if "lim" not in ctx:   # run() sets these; a step called alone gets its item's own chain
            ctx["lim"] = automation_limits.effective(ab, loading.LIMS, loading.CEILS)[0]
        if "chain" not in ctx: ctx["chain"] = s.fresh("item:%s" % item, me)
        ctx.setdefault("seen", list(ctx["chain"]["seen"]))
        if a in ("write_fact", "set_field") and fan_out.is_fanout(st["on"]):
            s.each(st, ctx, aid, item, cause, me, i)
        elif a == "write_fact":
            nid, body = runs_steps.resolve(st["on"], ctx, s.op), step_values.fill(st["body"], ctx)
            runs_steps.act(me, [{"op": "fact", "node": nid, "body": body, "source": step_values.fact_source(st, ctx, aid)}], s.wrote(ctx, cause, aid, nid, ["fact", runs_chain.stable(ctx["_raw"].get("body"), body, ctx)]))
        elif a == "require":   # a guard: read as run_as, the field must be the literal; nothing is written
            s.required(st, ctx, me)
        elif a == "set_field":
            s.set_field(me, runs_steps.resolve(st["on"], ctx, s.op), st, ctx, cause, aid)
        elif a == "create":
            s.create(st, ctx, ab, me, aid, cause)
        elif a in ("link", "unlink"):
            src, dst = runs_steps.resolve(st["src"], ctx, s.op), runs_steps.resolve(st["dst"], ctx, s.op)
            try: runs_steps.act(me, [{"op": a, "src": src, "dst": dst, "kind": st["kind"]}], s.wrote(ctx, cause, aid, src, [a, dst, st["kind"]]))
            except errors.Fail as f:   # the same link again writes nothing, as a create at the same key does
                if not (a == "link" and f.status == 409 and s.linked(me, src, dst, st["kind"])): raise
        elif a in ("end", "unend"):   # written as run_as, like every write step
            nid = runs_steps.resolve(st["on"], ctx, s.op)
            runs_steps.act(me, [{"op": a, "id": nid, "reason": st["reason"]}], s.wrote(ctx, cause, aid, nid, [a, st["reason"]]))
        elif a in outcomes.ONE_CALL:   # each has a method of its own
            getattr(s, outcomes.ONE_CALL[a])(i, st, ctx, ab, aid, item, cause)
        elif a in outcomes.OUTSIDE[1:]:   # the two fetches
            s.fetched(i, st, ctx, ab, aid, item, cause, me)
        # A step that works out what it writes (tally, grant, snapshot, put_copies, verify): the same step again for the same trigger node
        # along one chain is a loop.
        else:
            c2 = s.wrote(ctx, cause, aid, ctx.get("node") or aid, ["step", a])
            if a == "tally": s.tally(st, ctx, me, c2)
            elif a == "grant": s.grant(st, ctx, ab, me, c2)
            elif a == "snapshot": s.snapshot(st, ctx, ab, aid, item, c2)
            elif a == "put_copies": s.put_copies(st, ctx, ab, aid, item, c2)
            elif a == "verify": s.verify(st, ctx, ab, aid, item, c2)

    def fetched(s, i, st, ctx, ab, aid, item, cause, me):
        """fetch_url: a guarded GET (open_web.py); its answer is answer.* for the next steps, and nothing is written. keep_file_from: the
        same GET, kept as a node whose bytes the API serves, made as create makes one (in, key, body, also_in) with the step's own content,
        encoding and content_type; answer.* is {id, final, content_type, bytes}. A guard or a limit that says no fails the step."""
        ok, loc = values.value(st["url"], ctx)
        if not ok or not isinstance(loc, str): raise outcomes.Refused("the location's path is missing")
        try:
            if st["action"] == "fetch_url": ctx["answer"] = open_web.fetch_url(loc); return
            got = open_web.keep(loc, tuple(st.get("types") or open_web.KEEP_DEFAULT), st.get("max_px"))
        except open_web.Blocked as e: raise outcomes.Failed("fetch: %s" % e) from e
        s.keep_node(st, ctx, {k: st[k] for k in ("in", "key", "also_in") if k in st}, got, aid, cause, me)
        ctx["answer"] = {"id": ctx.pop("_kept_id", None), "final": got["final"], "content_type": got["content_type"], "bytes": got["bytes"]}

    def keep_node(s, st, ctx, mk, got, aid, cause, me):
        """The create step's write, with a body the worker filled: the content passes through no copy."""
        dst = runs_steps.resolve(mk["in"], ctx, s.op)
        if values.is_keyed(mk["key"]):
            ok, v = values.value(mk["key"]["key"], ctx)
            if not ok or not isinstance(v, (str, int)) or isinstance(v, bool) or not str(v): raise outcomes.Refused("the key's path is missing")
            node = {"op": "node", "key": "%s:%s" % (mk["key"]["prefix"], v), "space": runs_steps.resolve(mk["key"]["space"], ctx, s.op)}; kv = runs_chain.stable(ctx["_raw"]["key"].get("key"), v, ctx)
        else:
            ok, k = values.key_value(mk["key"], ctx)
            if not ok or not isinstance(k, (str, int)) or isinstance(k, bool): raise outcomes.Refused("the key's path is missing")
            node = {"op": "node", "key": "%s" % k}; kv = runs_chain.stable(ctx["_raw"].get("key"), k, ctx)
        filled = dict(step_values.fill({k: v for k, v in st["body"].items()}, ctx), content=got["content"], encoding="base64", content_type=got["content_type"])
        also = [{"op": "link", "src": "n", "dst": runs_steps.resolve(mk["also_in"], ctx, s.op), "kind": "in"}] if "also_in" in mk else []
        r = runs_steps.act(me, [dict(node, body=filled, **{"as": "n"}), {"op": "link", "src": "n", "dst": dst, "kind": "in"}] + also,
                s.wrote(ctx, cause, aid, dst, ["keep_file_from", kv]))
        ctx["_kept_id"] = (r[0] or {}).get("id") if isinstance(r, list) and r else None

    def set_field(s, me, nid, st, ctx, cause, aid):
        n = records_nodes.node_or_none(me, nid)
        if not n: raise outcomes.Refused("run_as may not see the target node")
        if not n.get("can_change"): raise outcomes.Refused("run_as may not change the target node")
        b = records_nodes.body_of(n)
        if "from" in st and b.get(st["field"]) != st["from"]:
            raise outcomes.Refused("%s does not hold the value the step expects (from): nothing written" % st["field"])
        ok, v = values.value(st["value"], ctx)
        if not ok: raise outcomes.Refused("the value's path is missing: nothing written")
        if "newer" in st:   # only when later than the guard field's time: an older event writes nothing
            ok, t = values.value(st["newer"]["value"], ctx); was = b.get(st["newer"]["field"])
            if not ok or clock.epoch(t) is None: raise outcomes.Refused("the newer value is not a time: nothing written")
            if was is not None:
                if clock.epoch(was) is None: raise outcomes.Refused("%s is not a time: nothing written" % st["newer"]["field"])
                if clock.epoch(t) <= clock.epoch(was): return
            b[st["newer"]["field"]] = t
        b[st["field"]] = v
        if b == records_nodes.body_of(n): return   # the node stays as it was: nothing is written, so nothing fires
        runs_steps.act(me, [{"op": "edit", "id": nid, "rev": n["rev"], "body": b}], s.wrote(ctx, cause, aid, nid, ["set", st["field"], runs_chain.stable((ctx.get("_raw") or st).get("value"), v, ctx)]))

    def wrote(s, ctx, cause, aid, node, what):
        """The cause of one write in the item's chain, with the write's fingerprint added to chain.seen. The same step of an automation
        writing the same value on the same node again in this chain is a loop: Loop (a Refused) is raised before anything is written."""
        if len(ctx["seen"]) >= ctx["lim"]["chain_seen"]:   # a path never carries more writes than the record's chain_seen
            raise loading.Loop("loop: this chain (%s) already carries %d writes on one path, the Limits record's chain_seen" % (ctx["chain"]["id"], len(ctx["seen"])))
        f = runs_chain.fingerprint(aid, node, [ctx.get("_step")] + list(what) + ([ctx["_each"]] if ctx.get("_each") else []))
        if f in ctx["seen"]:
            raise loading.Loop("loop: this automation already wrote the same %s on node %s in this chain (%s): stopped before writing it again"
                       % (what[0] if isinstance(what, list) else "value", node, ctx["chain"]["id"]))
        v = runs_chain.fingerprint(aid, "", ["return", ctx.get("_step")]); mine = ctx.setdefault("_visited", set())
        # Once per item: how often this automation's step ran along the path that led here, on any node (chain_revisits, Limits record). A
        # cycle repeats some step, so every cycle is bounded; different automations one after another are not.
        if v not in mine:
            n = ctx["seen"].count(v)
            if n >= ctx["lim"]["chain_revisits"]:
                raise loading.Loop("loop: this automation's step %s ran %d times already along this chain (%s), the Limits record's chain_revisits"
                           % (ctx.get("_step"), n, ctx["chain"]["id"]))
            mine.add(v); ctx["seen"].append(v)
        ctx["seen"].append(f)
        return dict(cause, chain={"id": ctx["chain"]["id"], "by": ctx["chain"]["by"], "seen": list(ctx["seen"])})
