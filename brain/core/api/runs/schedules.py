"""Runs due by the clock, for one record or for each of many."""

import datetime
import time
import traceback

from core.api.language import check
from core.api.language import clock
from core.api.language import forms
from core.api.language import triggers as language_triggers
from core.api.records import keys as records_keys
from core.api.records import nodes as records_nodes
from core.api.records import pace
from core.api.request import errors
from core.api.runs import fan_out
from core.api.runs import chain as runs_chain
from core.api.runs import figures
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import rows
from core.api.runs import state as runs_state
from core.api.runs import steps as runs_steps
from core.api.runs import triggers

SCHED: dict = {"ms": None, "at": None, "running": False}   # the last pass
# the error words of a refused listing; for any other failure it is the exception's type name
SCHEDULE_WORDS = ("limits", "walk_failed", "not_member", "scope")
EMPTY_RUN_SECONDS = 3600   # a for_each slot that finds no node files a run (items 0), unless the newest run is such a one younger than this


def slot_at(t, x):
    """the slot of the trigger t that x (Unix seconds) lies in, or None"""
    d = language_triggers.slot(t, x)
    return d[2] if d else None


def schedule_of(t):
    """the part of a schedule trigger that says when it is due; the same as core_run_schedule"""
    return {k: t[k] for k in ("every", "daily", "zone", "days") if k in t}


def tick(w):
    """One turn of the schedules loop: no slot is queued while events wait, in the stream or at the queue's head."""
    with w.reading:   # a read under way ends first
        if not w.caught_up or w.waits: w.put_off = True; return
    t0 = time.monotonic()
    with runs_state.CL: SCHED["running"] = True
    try: w.schedules()
    except Exception:
        with runs_state.CL: figures.PHASES["schedules"] += 1; runs_state.C["errors"] += 1
        print("worker: the schedules pass failed (counted: %d)" % figures.PHASES["schedules"], flush=True); traceback.print_exc()
    finally:
        with runs_state.CL: SCHED["ms"] = round((time.monotonic() - t0) * 1000); SCHED["at"] = clock.now_text(); SCHED["running"] = False


class Schedules:

    def retry_slot(s, a, word, e, slot, at, t0, fe):
        """trigger.retry (seconds): after a failed or refused run the slot runs again each `retry` seconds, until a run is done (which
        clears run_failed) or the next slot comes. No retry declared: none."""
        r = records_nodes.body_of(a)["trigger"].get("retry")
        if runs_state.EVERYWHERE and r and not fe: s.ran_elsewhere(a, e, slot, t0)
        f = s.run_failed.get(a["id"])
        if forms.is_int(r) and r > 0 and not fe and f is not None and t0 - f >= r and s.retried.get(a["id"]) != (slot, int(t0 // r)):
            s.retried[a["id"]] = (slot, int(t0 // r))
            s.enqueue(a, "%s/%s/%d/retry/%d" % (word, e, slot, int(t0 // r)), {"slot": slot, "at": at, "retry": int(t0 // r)}, 1,
                      s.fresh("every:%s/%d/retry/%d" % (a["id"], slot, int(t0 // r)), records_nodes.body_of(a)["run_as"]))

    def schedules(s):
        """Queues each schedule slot that came due, once per slot in this process; the item's key makes a repeat elsewhere write nothing.
        One automation's failure does not stop the others. A listing that raises or is refused marks its slot, so it is not tried again each
        turn, and is said once per revision, reason and slot as a refused run on the automation. A failure while queueing is said the same
        way, and the same slot or share is tried again after a minute.

        A pass goes on for SCHEDULES_S at most, but does at least one automation, and one item of it. The next pass goes on at the
        automation it stopped at (s.sched_at). A for_each slot stopped halfway keeps the rest of its share (s.fe_left: its slot, the nodes
        still to queue, its place in the listing). That rest is queued first on the automation's next turn, without listing again, and only
        then is the slot marked."""
        t0, end = time.time(), time.monotonic() + SCHEDULES_S
        autos = s.autos   # one copy: load() on another thread may replace s.autos
        order = list(autos); at = getattr(s, "sched_at", None); s.sched_at = None
        if at in autos: k = order.index(at); order = order[k:] + order[:k]   # from where the last pass stopped, round once
        left_ = s.fe_left
        s.fill_due()
        for k, aid in enumerate(order):
            if k and time.monotonic() >= end: s.sched_at = aid; break   # the pass's time is up: the next one goes on here
            a = autos[aid]
            word = e = slot = at = pos0 = info = None; listed = took = False; todo, nids, i = [], [], 0
            try:
                a = triggers.scheduled(a)
                due = language_triggers.slot(records_nodes.body_of(a)["trigger"], t0) if a else None
                if due is None: continue
                word, e, slot, at = due
                since, last = s.due_of(a)
                if word == "daily" and since > at: continue   # its time of day passed before the schedule took this form: it begins with its next
                fe = records_nodes.body_of(a)["trigger"].get("for_each")
                if not s.rebuilt(a, e, slot, fe, t0): continue   # once per process: the state its last run fact left
                left = left_.get(a["id"]) if fe else None
                # its schedule was edited: the rest is dropped
                if left and (left[0][0] != e or left[0][1] > slot): left_.pop(a["id"], None); left = None
                if left:   # a share stopped halfway, of this slot or the one before: its rest first
                    if s.retry_at.get(a["id"], 0) > t0: continue   # its queueing failed: tried again at most once a minute
                    left_.pop(a["id"]); (e, slot, at), todo, info = left
                else:
                    if s.slots.get(a["id"]) == (e, slot):
                        listed = True; s.retry_slot(a, word, e, slot, at, t0, fe)
                        continue
                    if s.retry_at.get(a["id"], 0) > t0: continue   # a queueing failure is tried again at most once a minute
                    pos0, took = s.fe_pos.get(a["id"]), True   # restored when queueing fails: the retry lists the same share
                    if fe:   # once per matching node, as on a create trigger (ctx.node is that node)
                        nids, why = fan_out.FanOut.for_each_list(s, a, fe, slot)
                        if why:   # refused: the slot queues none, and says why once
                            s.slots[a["id"]] = (e, slot); s.schedule_refused(a, slot, why[1], why[0]); continue
                        by = (getattr(s, "fe_by", None) or {}) if fe.get("grant") else {}
                        todo = [(nid, by.get(nid)) for nid in nids]   # with each node its person (for_each.grant), whom the item names
                        # The share's place in the listing, on each of its items: restore_each() rebuilds fe_pos from it after a restart.
                        info = {"from": pos0, "next": s.fe_pos.get(a["id"]), "last": nids[-1] if nids else None}
                listed = True   # what fails from here on is queueing, which is tried again
                if fe:
                    while i < len(todo):
                        nid, p = todo[i]
                        s.enqueue(a, "%s/%s/%d/%s" % (word, e, slot, nid), dict({"slot": slot, "at": at, "node": nid, "on": "each", "fe": info}, **({"person": p} if p else {})), 1,
                                  # the chain is counted on the node, not on the identity that all of them share
                                  s.fresh("every:%s/%d/%s" % (a["id"], slot, nid), nid))
                        i += 1
                        if i < len(todo) and time.monotonic() >= end: break   # time is up: the rest of the share on the next pass
                    if i < len(todo): left_[a["id"]] = ((e, slot, at), todo[i:], info); s.sched_at = aid; break
                    if took and not nids: s.empty_run(a, slot)   # no item, so no run of its own: this says that the slot ran
                else:
                    if word == "every" and last is not None and last < slot - 1 and (slot - 1) * e >= since: s.late(a, e, slot, last, t0)
                    s.enqueue(a, "%s/%s/%d" % (word, e, slot), {"slot": slot, "at": at}, 1, s.fresh("every:%s/%d" % (a["id"], slot), records_nodes.body_of(a)["run_as"]))
                s.slot_queued(a, slot)
                s.slots[a["id"]] = (e, slot); s.retry_at.pop(a["id"], None); s.list_busy.pop(a["id"], None)   # the whole share is queued: the slot is marked
            except Exception as x:   # this automation's slot is refused, and the next go on
                runs_state.bump("errors")
                why = "the schedule could not %s: %s" % ("queue its items" if listed else "list its nodes", type(x).__name__)
                # the exception's text: in the log only
                print("worker: schedule %s: %s: %s" % (a.get("id"), why, str(x)[:120]), flush=True)
                waits = None   # True while a listing refused for now waits for its next try; False once it is past its last
                if slot is not None and not listed: waits = s.not_listed(a["id"], e, slot, t0, x)
                elif took and listed:   # queueing failed: the same share next time, not before a minute
                    if pos0 is None: s.fe_pos.pop(a["id"], None)
                    else: s.fe_pos[a["id"]] = pos0
                    s.retry_at[a["id"]] = t0 + 60
                elif listed and i < len(todo):   # queueing a share's rest failed: the same rest, not before a minute
                    left_[a["id"]] = ((e, slot, at), todo[i:], info); s.retry_at[a["id"]] = t0 + 60
                busy = errors.for_now(x) and waits is not False   # a listing refused for now past its last try is said, as the core's refusal
                if errors.for_now(x) and waits is False: why = outcomes.BUSY % x.status
                s.schedule_refused(a, slot, why, type(x).__name__, busy=busy)

    def due_of(s, a):
        """(since, newest slot queued) of a's schedule, from its row (work/due.sql): since is when the schedule took its present form, so
        an install that writes the automation again with the same schedule changes nothing. Asked again only when the revision changed."""
        if not hasattr(s, "due"): s.due = {}
        got = s.due.get(a["id"])
        if got and got[0] == a.get("rev"): return got[1]
        since, slot = rows.due(s.wid, a["id"], schedule_of(records_nodes.body_of(a)["trigger"]), a.get("at"))
        s.due[a["id"]] = (a.get("rev"), (since.timestamp(), slot))
        return s.due[a["id"]][1]

    def slot_queued(s, a, slot):
        """the slot is queued: its row keeps it, so a slot that passes unqueued is seen after a restart too"""
        rows.due_queued(s.wid, a["id"], slot)
        if a["id"] in s.due: s.due[a["id"]] = (s.due[a["id"]][0], (s.due[a["id"]][1][0], slot))

    def late(s, a, e, slot, last, t0):
        """An «every» slot passed while nothing could be queued (a release held the lock, the worker was down): the newest that passed is
        queued now, once, under its own key, and its input says by how many seconds it is late and how many slots before it were passed."""
        was = slot - 1
        inp = {"slot": was, "at": was * e, "late": int(t0 - was * e - e), "passed": was - last - 1}
        s.enqueue(a, "every/%s/%d" % (e, was), inp, 1, s.fresh("every:%s/%d" % (a["id"], was), records_nodes.body_of(a)["run_as"]))
        print("worker: schedule %s: slot %d queued %d s late" % (a["id"], was, inp["late"]), flush=True)

    def fill_due(s):
        """The rows of schedules made before their table, a batch a pass, until none is left, each batch DRAIN_REST times its own length
        after the last (records/pace.py). A failure is tried on the next pass."""
        if getattr(s, "due_filled", False) or time.monotonic() < getattr(s, "due_fill_at", 0.0): return
        t = time.monotonic()
        try: s.due_filled = rows.due_fill(s.wid, 500) is None
        except Exception as x: runs_state.bump("errors"); print("worker: the schedules' rows were not filled: %s" % type(x).__name__, flush=True)
        s.due_fill_at = time.monotonic() + pace.DRAIN_REST * (time.monotonic() - t)

    def slot_ran(s, aid, b, word, e, starts, at):
        """The slot a run fact b is of: its item's input.slot when the item is of this schedule, else the slot of its time"""
        ib = records_nodes.body_of(rows.read(s.wid, s.op, b["item"]) or {}) if isinstance(b.get("item"), str) and b["item"] != aid else {}
        inp = ib.get("input") if isinstance(ib.get("input"), dict) else {}
        mine = ib.get("automation") == aid and str(ib.get("trigger", "")).startswith("%s/%s/" % (word, e)) and forms.is_int(inp.get("slot"))
        return inp["slot"] if mine else starts(at)

    def not_listed(s, aid, e, slot, t0, x):
        """A listing raised x: the slot is marked. When the core was busy it is not: the same share of it is listed again, not before a
        minute, until its slot is over. The listings refused for now are counted across slots until one answers: -> True while the count is
        under LIST_BUSY_TRIES (nothing is said yet), False past it (the refusal is said, once a slot) or when the slot is marked."""
        if errors.for_now(x):
            n = s.list_busy.get(aid, 0) + 1; s.list_busy[aid] = n; s.retry_at[aid] = t0 + 60
            return n < runs_state.LIST_BUSY_TRIES
        s.list_busy.pop(aid, None); s.slots[aid] = (e, slot); return False

    def rebuilt(s, a, e, slot, fe, t0):
        """restore() was done for this schedule, by now or before. While its reads are refused for now the slot waits and it is tried again,
        after each pause of BUSY_WAITS; past the last one the slot goes on without it, as after a read that fails."""
        aid = a["id"]; n = s.unread.get(aid, 0)
        if aid in s.restored: return True
        if n and s.retry_at.get(aid, 0) > t0: return False
        try: s.restore(a, e, slot, fe)
        except errors.Fail as f:
            print("worker: schedule %s: the core was busy (%s), its state is not rebuilt yet" % (aid, f.status), flush=True); runs_state.bump("errors")
            if n < len(runs_state.BUSY_WAITS):
                s.restored.discard(aid); s.unread[aid] = n + 1; s.retry_at[aid] = t0 + runs_state.BUSY_WAITS[n]; return False
        s.unread.pop(aid, None); return True

    def restore(s, a, e, slot, fe):
        """Rebuilds a schedule's state after a restart, the first time this process reads it: which slot ran, and whether its run failed.
        Both are kept in memory; without this a restarted worker would not retry a failed slot until the next one. For a for_each schedule,
        restore_each() does it. Else only a schedule that declares trigger.retry needs it.

        The state comes from the automation's newest run fact: the slot it ran for (its item's input.slot, else the slot of its time), how
        it ended and when. For this slot, refused or failed: the slot is marked and run_failed is that time, so the retry goes on at the
        same pace, each under a key of its own. Done: the slot is marked and does not run again. No fact for this slot, or a read that
        fails: nothing is changed, and the slot is queued under its own key, where an item already there runs once. A read refused for now
        raises, and nothing is changed.

        Not rebuilt: a run fact that the automation's node refused (filed on the item instead), and a slot whose queueing failed before the
        restart, which runs under its first retry key."""
        aid = a["id"]; s.restored.add(aid)
        r = records_nodes.body_of(a)["trigger"].get("retry")
        if aid in s.slots: return
        word, starts = ("every" if isinstance(e, int) else "daily"), lambda x: slot_at(records_nodes.body_of(a)["trigger"], x)
        if fe: return s.restore_each(a, word, e, slot, starts)
        if not (forms.is_int(r) and r > 0): return
        try:
            fs = (records_nodes.node_or_none(s.hand(aid), aid, ["run"]) or {}).get("facts") or []
            b = fs[0].get("body") if fs and isinstance(fs[0].get("body"), dict) else {}
            at = clock.epoch(b.get("at"))
            if at is None or b.get("state") not in ("done", "failed", "refused"): return
            if s.slot_ran(aid, b, word, e, starts, at) != slot: return
            s.slots[aid] = (e, slot)
            if b["state"] == "done": s.run_failed.pop(aid, None)
            else: s.run_failed[aid] = at
        except Exception as x:
            errors.raise_busy(x)
            runs_state.bump("errors"); print("worker: schedule %s: its retry state was not rebuilt: %s: %s" % (aid, type(x).__name__, str(x)[:120]), flush=True)

    def ran_elsewhere(s, a, e, slot, t0):
        """How the slot's run ended, when another process may have run it: read again from the automation's newest run, once a minute at
        most."""
        aid = a["id"]
        if s.asked.get(aid, 0) > t0: return
        s.asked[aid] = t0 + 60; kept = s.slots.pop(aid, None)
        try: s.restore(a, e, slot, None)
        except errors.Fail: runs_state.bump("errors")   # not read now: read again in a minute
        if kept is not None: s.slots.setdefault(aid, kept)

    def restore_each(s, a, word, e, slot, starts):
        """restore() for a for_each schedule: rebuilds its slot and its place in the listing (fe_pos), so that a restarted worker does not
        list every such schedule again at once, each from its start.

        They come from the newest run fact's item: its input.slot, and input.fe, the share's place in the listing (from, next, and its last
        node). This slot, and its last node's item is queued, or it was the slot's empty run: the slot is marked and not listed again, and
        fe_pos goes on at next. This slot, and its last node is not queued (stopped halfway): fe_pos is from, so the listing gives the same
        share, and the items already queued write nothing. An older slot: fe_pos is next, and this slot is listed. No such fact, or a read
        that fails: listed from the start. A read refused for now raises, and nothing is changed."""
        aid = a["id"]
        try:
            fs = (records_nodes.node_or_none(s.hand(aid), aid, ["run"]) or {}).get("facts") or []
            b = fs[0].get("body") if fs and isinstance(fs[0].get("body"), dict) else {}
            at = clock.epoch(b.get("at"))
            if at is None or b.get("state") not in ("done", "failed", "refused"): return
            if b.get("items") == 0 and not b.get("item"):   # the slot's empty run: it listed and found none
                if b["state"] == "done" and starts(at) == slot: s.slots[aid] = (e, slot)
                return
            if not isinstance(b.get("item"), str) or b["item"] == aid: return
            ib = records_nodes.body_of(rows.read(s.wid, s.op, b["item"]) or {}); inp = ib.get("input") if isinstance(ib.get("input"), dict) else {}
            fi = inp.get("fe")
            if not (ib.get("automation") == aid and str(ib.get("trigger", "")).startswith("%s/%s/" % (word, e)) and forms.is_int(inp.get("slot"))
                    and isinstance(fi, dict)) or inp["slot"] > slot: return
            pos = fi.get("next")
            if inp["slot"] == slot:
                last = fi.get("last")
                if isinstance(last, str) and rows.read(s.wid, s.op, records_keys.key_id(s.wid, "work:%s/%s/%s/%d/%s" % (aid, word, e, slot, last))): s.slots[aid] = (e, slot)
                else: pos = fi.get("from")   # stopped halfway: the same share again
            if isinstance(pos, list): s.fe_pos[aid] = tuple(pos)   # none: from the start
        except Exception as x:
            errors.raise_busy(x)
            runs_state.bump("errors"); print("worker: schedule %s: its for_each state was not rebuilt: %s: %s" % (aid, type(x).__name__, str(x)[:120]), flush=True)

    def empty_run(s, a, slot):
        """Files one run for a for_each slot that found no matching node: it queues no item, so no run fact would say that it ran. The run
        is done, ok, with items 0, wrote 0 and no item. None is filed when the automation's newest run fact is itself an empty one younger
        than EMPTY_RUN_SECONDS. A failure here is counted and logged, not raised."""
        aid = a["id"]; t0 = time.time()
        try:
            fs = (records_nodes.node_or_none(s.hand(aid), aid, ["run"]) or {}).get("facts") or []
            b = fs[0].get("body") if fs and isinstance(fs[0].get("body"), dict) else {}
            at = clock.epoch(b.get("at")) if b.get("items") == 0 else None
            if at is not None and t0 - at < EMPTY_RUN_SECONDS: return
            t = datetime.datetime.fromtimestamp(t0, datetime.timezone.utc).isoformat().replace("+00:00", "Z")
            loading.record(s.wid, aid, {"kind": "run", "state": "done", "at": t, "started": t, "ended": t, "ok": True, "items": 0, "writes": 0,
                                "wrote": 0, "rev": a["rev"] if forms.is_int(a.get("rev")) and a["rev"] >= 1 else 1},
                   runs_chain.item_cause(aid, a.get("rev"), aid, 1, chain=s.fresh("every:%s/%d" % (aid, slot), records_nodes.body_of(a)["run_as"])))
        except Exception as x:
            runs_state.bump("errors"); print("worker: schedule %s: its empty run was not filed: %s: %s" % (aid, type(x).__name__, str(x)[:120]), flush=True)

    def schedule_refused(s, a, slot, why, error, busy=False):
        """Says that a schedule slot queued nothing it should have: one refused run on the automation per (revision, error, slot). error:
        the exception's type name, or one of SCHEDULE_WORDS; the exception's text is in the log only. busy: the core refused it for now,
        and the slot is tried again: nothing is filed."""
        if busy: return
        k = (a.get("rev"), error, slot)   # not the message: it may change on each try
        if s.sched_why.get(a.get("id")) == k: return
        s.sched_why[a.get("id")] = k; runs_state.bump("refused")
        try:
            s.last_run(a["id"], {"automation_rev": a["rev"]}, a["id"], "refused", why, None,
                       runs_chain.item_cause(a["id"], a["rev"], a["id"], 1, chain=s.fresh("schedule:%s/%s" % (a["id"], slot), s.op)), error=error)
        except Exception as x:
            runs_state.bump("errors"); print("worker: schedule %s: its refused run was not filed: %s: %s" % (a.get("id"), type(x).__name__, str(x)[:120]), flush=True)

    def due_lead(s, me, d, nid, b, seen, top):
        """A due lead {on, field, default}: the whole seconds in `field` of the node `on` names (the record, or one it names, as a require
        step's `on`), read as run_as, at most `top` (the automation's due_lead_seconds, its needs applied). The default when that node is
        not named or not readable, or its field holds no whole number >= 0. seen: the nodes already read for this slot (node -> value). What
        a record holds never raises out of here, since one record would stop the whole listing: for instance an id that the pattern lets
        through and uuid refuses is a ValueError, and gives the default. A read refused for now does: it says nothing of the record."""
        ld = d["lead"]
        try: tid = runs_steps.resolve(ld["on"], {"node": nid, "record": b, "run_as": me}, s.op)
        except (outcomes.Refused, errors.Fail, ValueError, TypeError) as f:
            errors.raise_busy(f)
            return check.lead_default(d)
        if tid not in seen:
            if tid == nid: seen[tid] = b.get(ld["field"])
            else:
                t = records_nodes.node_or_none(me, tid)
                seen[tid] = records_nodes.body_of(t).get(ld["field"]) if t else None
        return check.lead_read(d, seen[tid], top)
SCHEDULES_S = 2.0   # one pass goes on for this long at most; the next goes on from where it stopped
