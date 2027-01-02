"""What the Keepers of an Automation can see and do about its runs."""

from core.api.nodes import asked
from core.api.request.refusal import Refusal, full_since
from core.api.request.transaction import as_caller

COLUMNS = ("run", "state", "why", "step", "queued", "began", "ended", "wrote")
MOST = 100                      # of a list: more than that many at a standstill are one fault, and the first tell it
NO_SUCH = "There is no such Automation, or its runs are not yours to see."


def runs_of(caller, automation, most=20):
    """* Its last runs, the newest first. Never a text of a person."""
    automation, most = asked.id_of(automation, "automation"), asked.whole(most, "most", 1, 100, 20)
    rows = _ask(caller, "SELECT %s FROM core_last_runs(%%s, %%s)" % ", ".join(COLUMNS), (automation, most))
    return [{name: value.isoformat() if hasattr(value, "isoformat") else value for name, value in zip(COLUMNS, row)} for row in rows]


def stopped(caller):
    """* What does nothing until I say so, in the Groups I keep: waiting, stopped by a fault or for want of something; off, switched off there. And trouble, what went wrong in the
    Worker itself or that the disk is full, for who keeps the Brain."""
    with as_caller(caller) as base:
        rows = [{**row._asdict(), "ended": row.ended.isoformat()} for row in base.execute("SELECT * FROM core_what_stopped()")]
        trouble = [said for (said,) in base.execute("SELECT core_trouble(%s)", (full_since(),))]
    return {"waiting": [one for one in rows if one["state"] != "off"][:MOST], "off": [one for one in rows if one["state"] == "off"][:MOST], "trouble": trouble}


def again(caller, run, aside=False):
    """* A run that failed or was refused goes on after its last Step, or is put aside. It begins like any other: all that claim.py asks is asked anew,
    and it acts as its Automation, never as the Keeper who said so."""
    run = asked.id_of(run, "run")
    if not isinstance(aside, bool): raise asked.refuse("aside is true or false")
    return {"run": run, "state": _ask(caller, "SELECT core_run_again(%s, %s)", (run, aside))[0][0]}


def switch(caller, automation, on, group):
    """* On or off for one Group. A run that waits asks again before it begins, so it does not run either."""
    automation, group = asked.id_of(automation, "automation"), asked.id_of(group, "group")
    if not isinstance(on, bool): raise asked.refuse("on is true or false")
    with as_caller(caller) as base: base.execute("SELECT core_switch_automation(%s, %s, %s)", (automation, group, on))
    return {"automation": automation, "group": group, "on": on}


def _ask(caller, sql, values):
    """Whoever keeps no Group it works for hears that it is not there."""
    try:
        with as_caller(caller) as base: return base.execute(sql, values)
    except Refusal as no:
        if no.status != 403: raise
        raise Refusal(404, "not_found", NO_SUCH) from no
