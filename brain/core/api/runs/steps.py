"""The steps of a run in their order, each written as the automation's own identity."""

import json
import re
import time
from copy import deepcopy

from core.api.connections import broker as connections_broker
from core.api.connections import grants
from core.api.language import bounds
from core.api.language import check
from core.api.language import clock
from core.api.language import forms
from core.api.language import repeats
from core.api.language import steps as language_steps
from core.api.language import triggers as language_triggers
from core.api.language import values
from core.api.records import batch
from core.api.records import keys as records_keys
from core.api.records import nodes as records_nodes
from core.api.request import context
from core.api.request import errors
from core.api.request import transaction
from core.api.runs import chain as runs_chain
from core.api.runs import fan_out
from core.api.runs import loading
from core.api.runs import open_web
from core.api.runs import outcomes
from core.api.runs import repeat
from core.api.runs import state as runs_state
from core.api.runs import step_values
from core.api.runs import triggers

# acting: as the worker (bookkeeping) or as an automation's identity (steps)
def act(caller, ops, cause=None, pre=None):
    """Writes ops as the caller, agent "worker", with core.cause on the transaction when given. pre(c): a check run first in the same
    transaction (an account target's checks)."""
    context.AGENT.v = "worker"; context.LOCAL.cause = json.dumps(cause) if cause else None
    # with a cause there is always a pre: a write without one may be grouped with others on another connection, which carries no cause
    own = caller is not None and caller == getattr(context.LOCAL, "run_as", None)
    if own and lease_lost(): raise outcomes.Refused(LOST)
    hands = getattr(context.LOCAL, "hands", None) if own else None
    if hands: context.AGENT.validate_effects = hands.later   # a model spoke in this run (agent_step.py)
    write = lambda: batch.write(caller, ops, pre=pre or (_same_tx if cause else None))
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


def _same_tx(c): return None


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


class Steps:

    def last_run(s, aid, ib, item, state, reason, step, cause, error=None):
        """Files the run record on the automation, for whoever sees it. Its reason is one word from a fixed list (outcomes.REASONS); the
        full text goes on the item as a run-detail note, which only holders of change read.

        writes: the node and edit ops its steps sent. wrote: the ops its steps applied (applied()), on_fail's included; a mapping counts
        what its answer fact says it wrote, so the two agree. On a refused or failed run wrote is 0, although each step is its own
        transaction and the steps before the one that stopped it stay applied: those writes are found by their cause (the item). A run whose
        `when` is false files no run fact."""
        t = clock.now_text(); ok = state == "done"
        b = {"kind": "run", "state": state, "at": t, "item": item, "rev": ib.get("automation_rev") or 1,
             "started": t, "ended": t, "ok": ok, "writes": 0, "wrote": 0}
        if getattr(context.LOCAL, "item", None) == item:   # this claim's own run
            b["started"], b["writes"] = context.LOCAL.started or t, int(context.LOCAL.writes or 0)
            if ok: b["wrote"] = int(getattr(context.LOCAL, "applied", 0) or 0)   # refused or failed: 0, whatever its earlier steps applied
        # a done run with a reason: a condition was not met (nothing to do), which is no error
        if reason and ok: b["reason"] = outcomes.reason_word(str(reason), state)
        # the word, as in reason; the text is in the run-detail note below
        elif reason: b["reason"] = b["error"] = outcomes.reason_word(str(reason), state)
        # a type name or a fixed word
        if isinstance(error, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", error): b["error"] = error
        if step is not None: b["step"] = step
        if ((ib.get("input") or {}) if isinstance(ib.get("input"), dict) else {}).get("retry") is not None: b["retry"] = True
        tr = triggers.trigger_of(s.autos.get(aid), ib.get("input"))
        h = int(time.time() // 3600)
        if state == "refused":   # counted by the run's one word, never by an id or a name
            w = b.get("reason") or "not runnable"
            with runs_state.CL:
                if w in outcomes.REFUSED_BY or len(outcomes.REFUSED_BY) < outcomes.REFUSED_WORDS: outcomes.REFUSED_BY[w] = outcomes.REFUSED_BY.get(w, 0) + 1
                else: outcomes.REFUSED_BY["other"] = outcomes.REFUSED_BY.get("other", 0) + 1
        if state in ("failed", "refused"): s.run_failed[aid] = time.time()   # a refused run is tried again too, within its slot
        elif ok: s.run_failed.pop(aid, None)
        # A schedule of less than an hour files a done run only when the outcome changed or on its first run in each clock hour. A refused
        # or failed run is always filed.
        quiet = ok and forms.is_int(tr.get("every")) and tr["every"] < 3600 and s.run_last.get(aid) == (True, h)
        s.run_last[aid] = (ok, h)
        if quiet: return
        # When the automation's own node refuses the run fact (the worker may not change that node), it goes on the item, which is the
        # worker's own node, and the log says so.
        try: loading.record(s.wid, aid, b, cause)
        except errors.Fail as f:
            runs_state.bump("errors"); print("run fact: %s refused it (%s); filed on item %s" % (aid, f.status, item), flush=True)
            if item != aid:
                try: loading.record(s.wid, item, dict(b, filed_on="item", refused=f.status), cause)
                except errors.Fail as g: print("run fact: item %s refused it too (%s)" % (item, g.status), flush=True)
        if reason:
            try: loading.record(s.wid, item, {"op": "run-detail", "state": state, "reason": str(reason)[:500]}, cause)
            except errors.Fail: runs_state.bump("errors")

    def on_fail(s, ab, ctx, aid, item, reason, chain, cause):
        """The automation's on_fail steps, up to the first that fails -> the run's reason, with that failure added"""
        for j, st in enumerate(ab.get("on_fail") or []):
            try:
                if "when" in st:   # {when, step}: only for the failure that its `when` names
                    if not triggers.when_true(st["when"], ctx): continue
                    st = st["step"]
                s.step(100 + j, st, ctx, ab, aid, item, cause)
            except loading.Loop as e:   # a loop inside on_fail is a stop too, filed as one
                reason = "%s; on_fail step %d: %s" % (reason, j, e); s.stop_chain(chain, aid, item, ctx.get("node"), str(e), cause); break
            except (outcomes.Refused, outcomes.Failed, errors.Fail) as e: reason = "%s; on_fail step %d: %s" % (reason, j, e); break
        return reason

    def run(s, item, ib):
        aid = ib["automation"]; a = getattr(context.LOCAL, "auto", None)
        if not (isinstance(a, dict) and a.get("id") == aid): a = s.autos[aid]
        inp = ib.get("input") or {}
        ab = records_nodes.body_of(triggers.view_of(a, inp) or a); me = ab["run_as"]   # with the one trigger that queued the item
        context.LOCAL.run_as = me
        ctx = {"node": inp.get("node"), "prev": inp.get("prev"), "fact": inp.get("fact"), "run_as": me, "item_body": ib}
        # an item without a valid chain gets one of its own
        chain = ib.get("chain") if runs_chain.valid_chain(ib.get("chain")) else s.fresh("item:%s" % item, me)
        ctx["chain"], ctx["seen"], ctx["lim"] = chain, list(chain["seen"]), (getattr(context.LOCAL, "eff", None) if a is getattr(context.LOCAL, "auto", None) else None) or s.eff.get(aid) or bounds.effective(ab, loading.LIMS, loading.CEILS)[0]
        cause = runs_chain.item_cause(aid, a["rev"], item, ib["depth"], inp.get("event"), chain)
        if not isinstance(ab.get("trigger"), dict):
            why = "the item names no trigger of this automation"
            runs_state.bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
        hooked = (ab.get("trigger") or {}).get("on") == "fact" and (ab.get("trigger") or {}).get("fact_kind") == "hook"
        if hooked and not (inp.get("on") == "fact" and ctx["node"]):   # a hook item names its fact; a copy is never trusted
            why = "a hook item carries no reference to its fact"
            runs_state.bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
        # the item holds references: the trigger fact is read as run_as
        if inp.get("on") in ("fact", "change", "end", "unlink") and ctx["node"]:
            b, by = s.trigger_fact(me, ctx["node"], inp.get("event"), hooked)
            if b is None:
                why = "run_as may not see the trigger fact"
                runs_state.bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
            # fact_by: who wrote it
            if inp["on"] in ("fact", "end", "unlink"): ctx["fact"], ctx["fact_by"], ctx["fact_source"] = b, by, getattr(context.LOCAL, "fact_source", "")
            else:
                try: ctx["prev"] = json.loads(b.get("prev") or "{}")
                except (ValueError, TypeError): ctx["prev"] = {}
        if ctx["node"]:
            n = records_nodes.node_or_none(me, ctx["node"])
            if not n:
                why = "run_as may not see the trigger node"
                runs_state.bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
            if inp.get("on") == "each" and n.get("ended"):   # a for_each node ended since its slot counts as absent
                why = "run_as may not see the trigger node: it has ended"
                runs_state.bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
            ctx["record"] = records_nodes.body_of(n)
            tg = (ab.get("trigger") or {}).get("grant")
            fg = ((ab.get("trigger") or {}).get("for_each") or {}).get("grant") if inp.get("on") == "each" else None
            if fg:   # for_each.grant: the person and their Grant, checked again here
                pid = s.grant_owner(me, ctx["node"], n, fg)
                if not pid or pid != inp.get("person"):
                    why = "the for_each grant's person has no good Grant on %s to run_as now, or the record is no longer theirs" % fg
                    runs_state.bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
                ctx["trigger"] = {"person": pid}
            if tg:   # a grant trigger: the person is found and checked again here, never taken from the item's copy alone
                who = s.grant_owner(me, ctx["node"], n, tg)
                if not who or who != inp.get("person"):
                    why = "the grant trigger's person has no good Grant on %s to run_as now, or the record is no longer theirs" % tg
                    runs_state.bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
                ctx["trigger"] = {"person": who}
        elif triggers.reads_trigger(ab):   # a schedule has no trigger node to read
            why = "a schedule has no trigger node: the steps may not name record, prev or fact"
            runs_state.bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
        # One clock per run, for its `when`, every {now}, now_plus and epoch({now}), and reduce's age_over. A step tried again keeps it; an
        # item claimed again is a new run with its own. Grants, waits, leases and timeouts read the real clock.
        ctx["_clock"] = clock.now()
        with runs_state.CL: runs_state.C["runs"] += 1; runs_state.SEEN["run_at"] = clock.now_text()
        try:
            if not triggers.when_true(ab.get("when"), ctx):   # a false `when` does nothing and writes nothing
                # the rest of a fan-out stopped here: recorded, not lost in silence
                if inp.get("next") is not None: loading.record(s.wid, item, {"op": "fanout-next-stopped", "why": "when"}, cause)
                return {"ok": True, "when": False}
        except (outcomes.Refused, errors.Fail) as e:
            errors.raise_busy(e)
            runs_state.bump("refused"); s.last_run(aid, ib, item, "refused", e, None, cause); return {"refused": str(e)}
        state, reason, at = "done", None, None
        steps = list(enumerate(ab["steps"]))
        pg = inp.get("next")
        if pg is not None:   # a next item of a fan-out step with items > 1: that step alone, from its cursor
            if fan_out.next_step(ab, pg, ctx["lim"]) is None:
                why = "a next item names no fan-out step of this automation with that many items"
                runs_state.bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
            ctx["next"], ctx["next_after"] = pg, pg["after"]
            steps = [x for x in steps[:pg["step"]] if x[1].get("action") == "require"] + [steps[pg["step"]]]   # with its guards again
        s.begun.add(item)   # from here on the run does not start over (queue.py, run_one)
        for i, st in steps:
            if lease_lost(): break
            retried = False; waits = iter(runs_state.BUSY_WAITS[:runs_state.BUSY_STEP])
            while True:
                # A step whose edit is refused 409 stale_revision (another write to its target landed between the step's read and its write)
                # is run again once. That is safe because nothing of it took effect: one act() is one transaction, so the refused batch
                # rolled back whole, and the step is run again only when no write at all committed during this try (LOCAL.commits unchanged)
                # and the step sends nothing outside. It starts from a deep copy of ctx taken before the first try, the chain's fingerprints
                # included, so it reads as the first try did and the same write is not mistaken for a loop. A second 409 refuses the run,
                # with the reason word "conflict". A step whose read was refused for now is run again in the same way, after a pause each
                # time; a write refused for now is not, but for past_locks. A ctx that cannot be copied: the step is not run again, and a 409 is a "conflict".
                try: back = deepcopy(ctx) if st.get("action") not in outcomes.OUTSIDE else None
                except Exception: back = None
                commits = getattr(context.LOCAL, "commits", 0)
                try: s.step(i, st, ctx, ab, aid, item, cause)
                except outcomes.NothingDone as e: state, reason, at = "done", str(e), i   # a condition not met: the run stops here, ok
                except outcomes.Refused as e: state, reason, at = "refused", str(e), i
                except outcomes.Failed as e: state, reason, at = "failed", str(e), i
                except errors.Fail as f:
                    kept = getattr(context.LOCAL, "commits", 0) == commits and st.get("action") not in outcomes.OUTSIDE
                    if read_again(f, waits, kept, back):
                        ctx.clear(); ctx.update(back); runs_state.bump("retried"); continue
                    if kept and outcomes.stale(f):
                        if not retried and back is not None:
                            retried = True; ctx.clear(); ctx.update(back); runs_state.bump("retried"); continue
                        state, reason, at = "refused", outcomes.STALE, i
                    else:
                        ctx["_core_status"] = f.status
                        state, reason, at = ("failed" if f.status in (503,) or f.status >= 500 else "refused"), refused_how(f), i
                break
            if reason is not None: break
        if lease_lost():   # the run that holds the item now files what happened
            runs_state.bump("errors"); return {"failed": LOST}
        looped = state == "refused" and outcomes.reason_word(reason, state) == "loop"
        if looped: s.stop_chain(chain, aid, item, ctx.get("node"), reason, cause)   # loud: the chain's stop beside the run fact
        # After a loop on_fail does not run, so it never carries the chain on. A next item runs on_fail for its own failure: its first item
        # may have succeeded, and nothing else would tell of it.
        if state != "done" and not looped:
            ctx["_on_fail"] = True
            ctx["failure"] = dict({"status": state, "reason": ctx.pop("_outside_reason", None) or reason, "step": at},
                                  **({"core": ctx.pop("_core_status")} if "_core_status" in ctx else {}))   # what on_fail reads
            reason = s.on_fail(ab, ctx, aid, item, reason, chain, cause)
        runs_state.bump(state if state != "done" else "done")
        s.last_run(aid, ib, item, state, reason, at, cause)
        return {"ok": state == "done", "state": state, "reason": reason, "step": at}

    def from_hook(s, src, by):
        """A hook fact counts only from the hook writer's identity, under its source prefix. fire() and run() both check it."""
        who = s.broker(); return bool(who) and str(src or "").startswith("broker:") and str(by) == str(who)

    def trigger_fact(s, me, node, event, hook=False):
        """(the body of fact `event` on `node`, who wrote it), read as run_as (me); (None, None) when it may not see the fact or the fact is
        not there; a read refused for now raises. hook: the fact must be a hook fact by the hook writer's identity, under its source prefix.
        fire() checks that, and so does every run, so an item written by hand never stands in for one."""
        if not forms.is_int(event) or event < 1: return None, None
        try: n = records_nodes.get_node(me, str(node), {"facts_before": [str(event + 1)], "facts_limit": ["1"]})
        except errors.Fail as x:
            errors.raise_busy(x)
            return None, None
        f = (n.get("facts") or [None])[0]
        if not (isinstance(f, dict) and f.get("id") == event and isinstance(f.get("body"), dict)): return None, None
        if hook and not (s.from_hook(f.get("source"), f.get("by")) and f["body"].get("kind") == "hook"): return None, None
        context.LOCAL.fact_source = str(f.get("source") or "")   # the grant step on a mapped fact checks this source; kept per thread
        return f["body"], str(f.get("by"))

    def step(s, i, st, ctx, ab, aid, item, cause):
        """one step, or, with `each`, the step for each of many; with `save_as` its result is kept for the steps after it"""
        hands, out = getattr(context.LOCAL, "hands", None), st["action"] in outcomes.OUTSIDE and st["action"] != "agent"
        if hands and out and hands.said_in(st): raise outcomes.Refused("%s: what a model wrote is not sent outside" % st["action"])
        r = (s.repeat if "each" in st else s.step_once)(i, st, ctx, ab, aid, item, cause)
        if "save_as" in st: ctx.setdefault("steps", {})[st["save_as"]] = r
        if hands and out: hands.words.discard("answer")   # the last answer is this step's now
        if st["action"] == "agent" and "save_as" in st: context.LOCAL.hands.words.add("steps")

    def step_once(s, i, st, ctx, ab, aid, item, cause):
        """-> what the step leaves: {id} of the record it made, {answer} of what it asked for, {} of any other"""
        st = repeats.plain(st); ctx.pop("_made", None)
        s.act_out(i, st, ctx, ab, aid, item, cause)
        if st["action"] == "create": return {"id": ctx.pop("_made", None)}
        if st["action"] not in outcomes.OUTSIDE: return {}
        got = {"answer": ctx.get("answer")}
        return dict(got, id=ctx["answer"]["id"]) if st["action"] == "keep_file_from" else got

    def required(s, st, ctx, me):
        """A guard, read as run_as: Refused when the node is not there, NothingDone when the condition is not met"""
        # fact: only facts of that kind
        n = records_nodes.node_or_none(me, resolve(st["on"], ctx, s.op), [st["fact"]] if "fact" in st else None)
        # an ended node counts as absent
        if not n or n.get("ended"): raise outcomes.Refused("run_as may not see the node the step requires%s" % (" (it has ended)" if n else ""))
        if "fact" in st:   # a fact of that kind that run_as may read is there, or, for the value null, none is
            has = any(isinstance(f, dict) and isinstance(f.get("body"), dict) and f["body"].get("kind") == st["fact"] for f in n.get("facts") or [])
            if has != (st["value"] == "exists"): raise outcomes.NothingDone("a %s fact is %s%s" % (st["fact"][:40], "there" if has else "not there", outcomes.NOTHING))
            return
        v = records_nodes.body_of(n).get(st["field"])
        # the type counts too: 1 is not true
        if v != st["value"] or type(v) is not type(st["value"]): raise outcomes.NothingDone("%s is not %s%s" % (st["field"], json.dumps(st["value"])[:40], outcomes.NOTHING))

    def create(s, st, ctx, ab, me, aid, cause):
        """Writes one new record and files it; ctx["_made"] is its id"""
        pre = None
        # the Collection is worked out and checked, never read from a field
        if language_steps.is_account(st["in"]): dst, pre = s.account_in(st["in"], ctx, me, ab)
        else: dst = resolve(st["in"], ctx, s.op)
        if values.is_keyed(st["key"]):   # in a group's key space; the core refuses a run_as outside the group
            ok, v = values.value(st["key"]["key"], ctx)
            if not ok or not isinstance(v, (str, int)) or isinstance(v, bool) or not str(v): raise outcomes.Refused("the key's path is missing")
            node = {"op": "node", "key": "%s:%s" % (st["key"]["prefix"], v), "space": resolve(st["key"]["space"], ctx, s.op)}
            kv = runs_chain.stable(ctx["_raw"]["key"].get("key"), v, ctx)
        else:
            ok, k = values.key_value(st["key"], ctx)
            if not ok or not isinstance(k, (str, int)) or isinstance(k, bool): raise outcomes.Refused("the key's path is missing")
            node = {"op": "node", "key": "%s" % k}
            kv = runs_chain.stable(ctx["_raw"].get("key"), k, ctx)
        also = [{"op": "link", "src": "n", "dst": resolve(st["also_in"], ctx, s.op), "kind": "in"}] if "also_in" in st else []
        # the same key again: the core answers existing and writes nothing
        r = act(me, [dict(node, body=step_values.fill(st["body"], ctx), **{"as": "n"}),
                 {"op": "link", "src": "n", "dst": dst, "kind": "in"}] + also, s.wrote(ctx, cause, aid, dst, ["create", kv]), pre)
        ctx["_made"] = (r[0] or {}).get("id") if isinstance(r, list) and r else None

    def act_out(s, i, st, ctx, ab, aid, item, cause):
        ctx["_raw"], ctx["_step"] = st, ("on_fail:%d" % (i - 100) if ctx.get("_on_fail") else i)   # the step as written, and its own index
        # {new: "uuid"}: a uuid5 of (item, step, name), the same when the item runs again
        st = values.bind_new(st, connections_broker.NS, item + repeat.tag(ctx), i)
        me = ab["run_as"]; a = st["action"]
        if "lim" not in ctx:   # run() sets these; a step called alone gets its item's own chain
            ctx["lim"] = bounds.effective(ab, loading.LIMS, loading.CEILS)[0]
        if "chain" not in ctx: ctx["chain"] = s.fresh("item:%s" % item, me)
        ctx.setdefault("seen", list(ctx["chain"]["seen"]))
        if a in ("write_fact", "set_field") and fan_out.is_fanout(st["on"]):
            s.each(st, ctx, aid, item, cause, me, i)
        elif a == "write_fact":
            nid, body = resolve(st["on"], ctx, s.op), step_values.fill(st["body"], ctx)
            act(me, [{"op": "fact", "node": nid, "body": body, "source": step_values.fact_source(st, ctx, aid)}], s.wrote(ctx, cause, aid, nid, ["fact", runs_chain.stable(ctx["_raw"].get("body"), body, ctx)]))
        elif a == "require":   # a guard: read as run_as, the field must be the literal; nothing is written
            s.required(st, ctx, me)
        elif a == "set_field":
            s.set_field(me, resolve(st["on"], ctx, s.op), st, ctx, cause, aid)
        elif a == "create":
            s.create(st, ctx, ab, me, aid, cause)
        elif a in ("link", "unlink"):
            src, dst = resolve(st["src"], ctx, s.op), resolve(st["dst"], ctx, s.op)
            try: act(me, [{"op": a, "src": src, "dst": dst, "kind": st["kind"]}], s.wrote(ctx, cause, aid, src, [a, dst, st["kind"]]))
            except errors.Fail as f:   # the same link again writes nothing, as a create at the same key does
                if not (a == "link" and f.status == 409 and s.linked(me, src, dst, st["kind"])): raise
        elif a in ("end", "unend"):   # written as run_as, like every write step
            nid = resolve(st["on"], ctx, s.op)
            act(me, [{"op": a, "id": nid, "reason": st["reason"]}], s.wrote(ctx, cause, aid, nid, [a, st["reason"]]))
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
        dst = resolve(mk["in"], ctx, s.op)
        if values.is_keyed(mk["key"]):
            ok, v = values.value(mk["key"]["key"], ctx)
            if not ok or not isinstance(v, (str, int)) or isinstance(v, bool) or not str(v): raise outcomes.Refused("the key's path is missing")
            node = {"op": "node", "key": "%s:%s" % (mk["key"]["prefix"], v), "space": resolve(mk["key"]["space"], ctx, s.op)}; kv = runs_chain.stable(ctx["_raw"]["key"].get("key"), v, ctx)
        else:
            ok, k = values.key_value(mk["key"], ctx)
            if not ok or not isinstance(k, (str, int)) or isinstance(k, bool): raise outcomes.Refused("the key's path is missing")
            node = {"op": "node", "key": "%s" % k}; kv = runs_chain.stable(ctx["_raw"].get("key"), k, ctx)
        filled = dict(step_values.fill({k: v for k, v in st["body"].items()}, ctx), content=got["content"], encoding="base64", content_type=got["content_type"])
        also = [{"op": "link", "src": "n", "dst": resolve(mk["also_in"], ctx, s.op), "kind": "in"}] if "also_in" in mk else []
        r = act(me, [dict(node, body=filled, **{"as": "n"}), {"op": "link", "src": "n", "dst": dst, "kind": "in"}] + also,
                s.wrote(ctx, cause, aid, dst, ["keep_file_from", kv]))
        ctx["_kept_id"] = (r[0] or {}).get("id") if isinstance(r, list) and r else None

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
        act(me, [{"op": "edit", "id": nid, "rev": n["rev"], "body": b}], s.wrote(ctx, cause, aid, nid, ["set", st["field"], runs_chain.stable((ctx.get("_raw") or st).get("value"), v, ctx)]))

    def go_on(s, st, ctx, aid, item, cause, i, cursor):
        """each_linked.items: the rest of a capped or unread fan-out step goes on as a new work item of the same automation, with the same
        trigger input, its chain and depth 1. It runs only that step, and the require steps before it, from the link after the last one
        taken. A step takes at most `items` work items in all (1 when absent), never above the Limits record's fanout_items; each capped one
        records the cap.

        Only a depth-1 item goes on, so one event may reach items x fanout_nodes linked records and the automations it sets off keep
        fanout_nodes. An on_fail step never goes on, and any other only after its own writes. A next item carries the first item's chain as
        it was queued: it is a sibling, never a revisit. It needs the item's own body, which run() keeps in ctx, so a step run outside run()
        never goes on."""
        ib = ctx.get("item_body"); el = st["on"]["each_linked"]
        most = min(el.get("items", 1), ctx["lim"].get("fanout_items", 1))
        n = ((ctx.get("next") or {}).get("n") or 1) + 1
        if not isinstance(ib, dict) or not forms.is_int(i) or not 0 <= i < 100 or not forms.is_int(most) or n > most or aid not in s.autos: return
        if ib.get("depth") != 1:   # only the first automation of a chain goes on
            loading.record(s.wid, item, {"op": "fanout-next-refused", "why": "depth"}, cause); return
        base = str(ib.get("trigger")).split("/next-")[0].split("/again-")[0]   # an again of the first item uses its next keys again
        key = "%s/next-%d-%d" % (base, i, n)
        inp = dict(ib.get("input") or {}, next={"step": i, "after": cursor or "", "n": n})
        s.enqueue(s.autos[aid], key, inp, 1, ctx["chain"])
        loading.record(s.wid, item, {"op": "fanout-next", "next": key, "n": n}, cause)

    def check_grant(s, person, connection, call, me):
        gid = grants.grant_of(person, connection, me); g = records_nodes.node_or_none(s.op, gid, ["grant"])
        why = grants.grant_problem(g, (g or {}).get("facts", []), person, connection, me, s.broker(), call)
        if why: raise outcomes.Refused(why)
        return gid

    def grant(s, st, ctx, ab, me, cause):
        """Gives `see` on one node to the account group of the Person that the broker's hook fact, or a mapped fact, names. The rules:
        run_as wrote the node's current revision and may change it. The node is a record, never a Collection or a Group, since `see` on one
        of those would show everything filed in it or held by it. A Person from a mapped fact counts only when a per_person mapping of
        run_as wrote it, under the broker's source. The group is the node at that Person's own key account-group:<person>, read as the
        operator, and must be a Group.

        A live see or change the group already holds without an end: done, nothing written. The node's checks run again in the write's own
        transaction with its row locked (grant_checks), so a revision by another writer between the read and the write refuses."""
        tr = ab.get("trigger") or {}
        hook = tr.get("on") == "fact" and tr.get("fact_kind") == "hook" and ctx.get("fact")
        mapped = tr.get("on") == "fact" and tr.get("fact_kind") == "mapped" and ctx.get("fact")
        if not (hook or mapped): raise outcomes.Refused("grant: only under the broker's hook fact or a mapped fact")
        if st.get("kind") != "see": raise outcomes.Refused("grant: see only")
        src = st.get("to", {}).get("account_group")
        if not (isinstance(src, dict) and set(src) == {"copy"} and str(src["copy"]).startswith("fact.")): raise outcomes.Refused("grant: the Person is copied from the hook fact only")
        if mapped and not hook:   # the test account_in makes, and the broker's source on the fact
            f = ctx.get("fact") or {}
            m = records_nodes.node_or_none(s.op, f.get("mapping")) if isinstance(f.get("mapping"), str) and forms.UUID.match(f["mapping"]) else None
            if not (src == {"copy": language_steps.MAPPED_PERSON} and f.get("kind") == "mapped" and ctx.get("fact_by") == str(me)
                    and str(ctx.get("fact_source", "")).startswith("broker:") and m and loading.by_operator(m)
                    and not check.check_mapping(records_nodes.body_of(m)) and records_nodes.body_of(m).get("per_person") is True):
                raise outcomes.Refused("grant: the Person is not one a per_person mapping of run_as wrote")
        nid = resolve(st["on"], ctx, s.op)
        ok, person = values.value(src, ctx)
        if not ok or not isinstance(person, str) or not forms.UUID.match(person): raise outcomes.Refused("grant: no Person to give sight to")
        n = records_nodes.node_or_none(me, nid)
        if not n: raise outcomes.Refused("grant: run_as may not see the target node")
        if not n.get("can_change"): raise outcomes.Refused("grant: run_as may not change the target node")
        if str(n.get("by")) != str(me): raise outcomes.Refused("grant: the target was last written by another than run_as")
        if records_nodes.body_of(n).get("kind") in GRANT_NOT: raise outcomes.Refused("grant: the target is a Collection or a Group")
        group = records_keys.key_id(person, grants.ACCOUNT_GROUP + person)
        g = records_nodes.node_or_none(s.op, group)
        if not g or records_nodes.body_of(g).get("kind") != "Group": raise outcomes.Refused("grant: no account group")
        if any(str(x.get("holder")) == group and x.get("kind") in ("see", "change") and not x.get("until") for x in n.get("grants") or []): return
        def pre(c):
            why = grant_checks(c, me, nid)
            if why: raise outcomes.Refused("grant: %s" % why)
        act(me, [{"op": "link", "src": group, "dst": nid, "kind": "see"}], cause, pre=pre)

    def account_in(s, t, ctx, me, ab=None):
        """create's `in` {account, of, grant} -> (the Collection's id, pre(c): the checks a to f in the write's own transaction,
        step_values.account_checks). The Person comes from a hop with `via` and `by`, read like any keyed target, or from a copy, where
        check.py allows one: of the broker's hook fact, or of a mapped fact that a per_person mapping of run_as wrote. On a schedule a
        copied `of` is only the slot's own Person (own_slot). The account group is at that Person's own key and the Collection at the
        literal key in the group's key space: no id is read from any field. A miss raises Refused, "account target: ...". ab: the
        automation's body; when absent, that of the automation the item names."""
        if ab is None: ab = records_nodes.body_of((getattr(s, "autos", None) or {}).get((ctx.get("item_body") or {}).get("automation")) or {"body": "{}"})
        tr = ab.get("trigger") if isinstance(ab.get("trigger"), dict) else {}
        try:
            if values.is_copy(t["of"]) and language_triggers.is_schedule(tr): s.own_slot(t, ctx, me, ab)
            if not values.is_copy(t["of"]): person = resolve(t["of"], ctx, s.op)
        except outcomes.Refused as e: raise outcomes.Refused("account target: %s" % e) from e
        if values.is_copy(t["of"]):
            if t["of"] == {"copy": language_steps.MAPPED_PERSON}:   # only a per_person row that run_as itself wrote
                f = ctx.get("fact") or {}
                m = records_nodes.node_or_none(s.op, f.get("mapping")) if isinstance(f.get("mapping"), str) and forms.UUID.match(f["mapping"]) else None
                if not (f.get("kind") == "mapped" and ctx.get("fact_by") == str(me) and m and loading.by_operator(m)
                        and not check.check_mapping(records_nodes.body_of(m)) and records_nodes.body_of(m).get("per_person") is True):
                    raise outcomes.Refused("account target: the Person is not one a per_person mapping of run_as wrote")
            ok, person = values.value(t["of"], ctx); trusted = me
        else: ok, trusted = True, t["of"]["by"]
        if not ok or not isinstance(person, str) or not forms.UUID.match(person): raise outcomes.Refused("account target: no Person to file for")
        group = records_keys.key_id(person, grants.ACCOUNT_GROUP + person)
        coll = records_keys.space_key_id(group, t["account"])
        gid, broker = grants.grant_of(person, t["grant"], trusted), s.broker()
        def pre(c):
            why = step_values.account_checks(c, me, s.op, person, group, coll, gid, t["grant"], trusted, broker)
            if why: raise outcomes.Refused("account target: %s" % why)
        return coll, pre

    def own_slot(s, t, ctx, me, ab):
        """On a schedule, a copied `of` is only the own Person of a slot of for_each {kind: Person, grant: C} ({copy: node},
        language/steps.py own_person_slot), with `grant` C. That Person must be ctx.trigger.person, which run() sets only after grant_owner
        found them again with their Grant good, and the item's own node, still a live Person that run_as sees; and their Grant on C is good,
        read again here. Check f reads it once more in the write's own transaction. Raises Refused, which the caller words, else None."""
        fe, held = ab["trigger"].get("for_each") or {}, (ctx.get("trigger") or {}).get("person")
        inp = (ctx.get("item_body") or {}).get("input") or {}
        if not (language_steps.own_person_slot(ab) and t["of"] == {"copy": "node"} and t["grant"] == fe.get("grant") and inp.get("on") == "each"
                and isinstance(held, str) and held == ctx.get("node") == inp.get("node")):
            raise outcomes.Refused("a schedule files only in the slot's own Person's collection, under its for_each grant")
        n = records_nodes.node_or_none(me, held)
        if not n or n.get("ended") or records_nodes.body_of(n).get("kind") != "Person": raise outcomes.Refused("the slot's Person is not one run_as sees now")
        if not s.grant_good(held, fe["grant"], me): raise outcomes.Refused("f: the slot's Person has no good Grant on %s to run_as now" % fe["grant"])


GRANT_NOT = ("Collection", "Group")   # kinds a grant step never targets


def grant_checks(c, me, nid):
    """The grant step's checks of its target in the grant's own transaction: as run_as, with the row locked FOR UPDATE under
    core_may_change, its current revision by run_as, and not a Collection or a Group -> None, or why."""
    transaction.act_as(c, me)
    r = c.execute("SELECT body, by::text FROM node WHERE id = %s AND core_may_change(id) FOR UPDATE", (nid,)).fetchone()
    if not r: return "run_as may not change the target node"
    if str(r[1]) != str(me): return "the target was last written by another than run_as"
    try: b = json.loads(r[0]) if isinstance(r[0], str) else r[0]
    except (TypeError, ValueError): b = None
    if not isinstance(b, dict): return "the target has no body"
    if b.get("kind") in GRANT_NOT: return "the target is a Collection or a Group"
    return None
