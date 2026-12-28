"""A run: its steps in their order, each once, and how it ended, filed on its automation."""

import json
import re
import time
from copy import deepcopy

from core.api.language import automation_limits
from core.api.language import clock
from core.api.language import forms
from core.api.language import repeats
from core.api.records import nodes as records_nodes
from core.api.request import context
from core.api.request import errors
from core.api.runs import chain as runs_chain
from core.api.runs import fan_out
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import state as runs_state
from core.api.runs import step_kinds as runs_steps
from core.api.runs import triggers


class RunSteps:
    """The run of one claimed item, step by step, as the automation's own identity."""

    def run(s, item, ib):
        aid = ib["automation"]; a = getattr(context.LOCAL, "auto", None)
        if not (isinstance(a, dict) and a.get("id") == aid): a = s.autos[aid]
        inp = ib.get("input") or {}
        ab = records_nodes.body_of(triggers.view_of(a, inp) or a); me = ab["run_as"]   # with the one trigger that queued the item
        context.LOCAL.run_as = me
        ctx = {"node": inp.get("node"), "prev": inp.get("prev"), "fact": inp.get("fact"), "run_as": me, "item_body": ib}
        # an item without a valid chain gets one of its own
        chain = ib.get("chain") if runs_chain.valid_chain(ib.get("chain")) else s.fresh("item:%s" % item, me)
        ctx["chain"], ctx["seen"], ctx["lim"] = chain, list(chain["seen"]), (getattr(context.LOCAL, "eff", None) if a is getattr(context.LOCAL, "auto", None) else None) or s.eff.get(aid) or automation_limits.effective(ab, loading.LIMS, loading.CEILS)[0]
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
                ctx["prev"] = s.body_before(me, ctx["node"], b)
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
            if runs_steps.lease_lost(): break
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
                    if runs_steps.read_again(f, waits, kept, back):
                        ctx.clear(); ctx.update(back); runs_state.bump("retried"); continue
                    if kept and outcomes.stale(f):
                        if not retried and back is not None:
                            retried = True; ctx.clear(); ctx.update(back); runs_state.bump("retried"); continue
                        state, reason, at = "refused", outcomes.STALE, i
                    else:
                        ctx["_core_status"] = f.status
                        state, reason, at = ("failed" if f.status in (503,) or f.status >= 500 else "refused"), runs_steps.refused_how(f), i
                break
            if reason is not None: break
        if runs_steps.lease_lost():   # the run that holds the item now files what happened
            runs_state.bump("errors"); return {"failed": runs_steps.LOST}
        looped = state == "refused" and outcomes.reason_word(reason, state) == "loop"
        if looped: s.stop_chain(chain, aid, item, ctx.get("node"), reason, cause)   # loud: the chain's stop beside the run fact
        # After a loop on_fail does not run, so it never carries the chain on. A next item runs on_fail for its own failure: its first item
        # may have succeeded, and nothing else would tell of it.
        if state != "done" and not looped:
            ctx["_on_fail"] = True
            ctx["failure"] = dict({"status": state, "reason": outcomes.reason_word(reason, state), "step": at},   # a word: on_fail may copy it anywhere
                                  **({"core": ctx.pop("_core_status")} if "_core_status" in ctx else {}))   # what on_fail reads
            reason = s.on_fail(ab, ctx, aid, item, reason, chain, cause)
        runs_state.bump(state if state != "done" else "done")
        s.last_run(aid, ib, item, state, reason, at, cause)
        return {"ok": state == "done", "state": state, "reason": reason, "step": at}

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
        n = records_nodes.node_or_none(me, runs_steps.resolve(st["on"], ctx, s.op), [st["fact"]] if "fact" in st else None)
        # an ended node counts as absent
        if not n or n.get("ended"): raise outcomes.Refused("run_as may not see the node the step requires%s" % (" (it has ended)" if n else ""))
        if "fact" in st:   # a fact of that kind that run_as may read is there, or, for the value null, none is
            has = any(isinstance(f, dict) and isinstance(f.get("body"), dict) and f["body"].get("kind") == st["fact"] for f in n.get("facts") or [])
            if has != (st["value"] == "exists"): raise outcomes.NothingDone("a %s fact is %s%s" % (st["fact"][:40], "there" if has else "not there", outcomes.NOTHING))
            return
        v = records_nodes.body_of(n).get(st["field"])
        # the type counts too: 1 is not true
        if v != st["value"] or type(v) is not type(st["value"]): raise outcomes.NothingDone("%s is not %s%s" % (st["field"], json.dumps(st["value"])[:40], outcomes.NOTHING))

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

    def last_run(s, aid, ib, item, state, reason, step, cause, error=None):
        """Files the run record on the automation, for whoever sees it. Its reason is one word from a fixed list (outcomes.REASONS); the
        full text goes on the item as a run-detail note, which only holders of change read.

        writes: the node and edit ops its steps sent. wrote: the ops its steps applied (runs_steps.applied()), on_fail's included; a mapping counts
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
