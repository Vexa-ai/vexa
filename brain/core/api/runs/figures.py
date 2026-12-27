"""What the loops count and time of themselves, as /readyz shows it."""

import datetime
import time
import traceback

from core.api.connections import calls
from core.api.connections import grants
from core.api.runs import outcomes
from core.api.runs import schedules
from core.api.runs import state as runs_state

PHASES = {"triggers": 0, "schedules": 0, "work": 0, "connections": 0, "clock": 0, "lifetime": 0, "stale": 0}   # failures caught in a phase, by phase
# the last turn of the triggers loop, under CL
TRIG = {"windows": 0, "events": 0, "outside": 0, "fired": 0, "reads": 0, "ms": {"top": 0, "prep": 0, "read": 0, "fire": 0}}


def trig_ms(tc, k, t0):
    """Adds the ms since t0 to this turn's breakdown (tc: the triggers thread's own, written to TRIG once a turn)."""
    tc["ms"][k] = tc["ms"].get(k, 0) + int((time.monotonic() - t0) * 1000)


def new_tc():
    """An empty breakdown of one turn."""
    return {"windows": 0, "events": 0, "outside": 0, "fired": 0, "dropped": 0, "reads": 0,
            "ms": {"top": 0, "prep": 0, "held": 0, "read": 0, "fire": 0, "place": 0}}


QSEEN = {"event_items_open": None, "oldest_open_event_at": None, "at": None}   # the queue loop's last look at the queue, under CL


def phase(name, fn):
    """One phase of a loop's turn: its time is kept in SEEN, and its failure is caught, printed and counted (PHASES, shown by /readyz as
    worker_phase_errors), so a failed phase never stops the next. The schedules loop and the runners count their own failures. -> True when
    it ran through"""
    t0 = time.monotonic()
    with runs_state.CL: runs_state.NOW[name] = t0
    try: fn(); return True
    except Exception:
        with runs_state.CL: PHASES[name] += 1; runs_state.C["errors"] += 1
        print("worker: the %s phase failed (counted: %d); the tick goes on" % (name, PHASES[name]), flush=True); traceback.print_exc()
        return False
    finally:
        with runs_state.CL: runs_state.NOW.pop(name, None); runs_state.SEEN["phase_ms"][name] = round((time.monotonic() - t0) * 1000)


def seen():
    """The worker as this process sees it, for /readyz: information, never judged, with no database read. Counts, times and fixed words
    only, no ids.

      on, standby             automations run here; another process leads
      claims, runs, ...       counts since the start; refused_by: refused runs by reason word
      busy_waits              turns an event waited for a lock or a busy database; busy_given_back: runs given back to the queue busy
      behind                  the last read of the stream stopped before now
      last_tick_ms            how long each phase took last time; last_tick_total_ms, last_tick_at: the triggers loop's last turn
      tick_now                the phases under way, the longest named; None when there is none
      oldest_unprocessed_event_age_s
                              the age of the current window's lower edge: every event below it is fired. None before the first window. Caught
                              up, it stays within about one read (a change named, or CLAIM_S); when it grows, the worker is behind or stuck
      loads, last_load_...    how often the automations were read again, and why. automation: a revision or an end; identity: the same of a
                              run_as identity; setup: a Setup landed, ended or changed; other: the first read, worker:automations, the Limits
                              record, a failed turn. loads_skipped: windows where only facts, such as run facts, named an automation
      runners                 how many there are, and how many claim or run now
      queue                   the queue loop's last look (events_open): whether an event item is open, the oldest one's age, how long ago
      schedules, triggers     the last schedules pass; the last triggers turn, in counts and ms by part
      sight                   the last pass of grants.sight_net; None where no broker is configured"""
    mono = time.monotonic(); w = runs_state.INST[0] if runs_state.INST else None
    with runs_state.CL: c = dict(runs_state.C); rb = dict(outcomes.REFUSED_BY); sn = dict(runs_state.SEEN, phase_ms=dict(runs_state.SEEN["phase_ms"])); now = dict(runs_state.NOW); ld = dict(runs_state.LOADS); busy = runs_state.RUN["busy"]; qs = dict(QSEEN); sc = dict(schedules.SCHED); tg = dict(TRIG, ms=dict(TRIG["ms"]))
    win = w.win if w else None; age = None
    try:
        if win and win.get("t"):
            t = datetime.datetime.fromisoformat(str(win["t"]).replace("Z", "+00:00"))
            age = round((datetime.datetime.now(datetime.timezone.utc) - t).total_seconds(), 1)
    except Exception: age = None
    return {"on": bool(c["on"]), "standby": bool(c["standby"]), "ticks": c["ticks"], "errors": c["errors"],
            "claims": c["claims"], "runs": c["runs"], "done": c["done"], "failed": c["failed"], "refused": c["refused"], "refused_by": rb, "queued": c["queued"],
            "busy_waits": c["busy_waits"], "busy_given_back": c["busy_given_back"],
            "behind": bool(w.more) if w else None, "last_tick_ms": sn["phase_ms"], "last_tick_total_ms": sn["tick_ms"],
            "last_tick_at": sn["tick_at"], "last_claim_at": sn["claim_at"], "last_run_at": sn["run_at"],
            # the longest under way
            "tick_now": None if not now else {"s": round(mono - min(now.values()), 1), "phase": min(now, key=now.get),
                                              "phase_s": round(mono - min(now.values()), 1), "ms": {k: round((mono - t) * 1000) for k, t in now.items()}},
            "oldest_unprocessed_event_age_s": age,
            "loads": ld["loads"], "last_load_ms": ld["ms"], "last_load_reason": ld["reason"], "loads_skipped": ld["skipped"],
            "loads_whole": ld.get("whole", 0), "loads_partial": ld.get("partial", 0), "loads_differ": ld.get("differ", 0),
            "runners": {"n": len(w.runners) if w else 0, "busy": busy, "idle": max(0, (len(w.runners) if w else 0) - busy)},
            "queue": {"event_items_open": qs["event_items_open"],
                      "oldest_open_event_age_s": round(time.time() - qs["oldest_open_event_at"], 1) if qs["oldest_open_event_at"] else None,
                      "checked_s_ago": round(time.time() - qs["at"], 1) if qs["at"] else None},
            "schedules": {"running": sc["running"], "last_ms": sc["ms"], "last_at": sc["at"]},
            "triggers": tg,
            "sight": dict(grants.SIGHT_SEEN) if calls.CFG is not None else None}


def phase_errors():
    with runs_state.CL: return dict(PHASES)
