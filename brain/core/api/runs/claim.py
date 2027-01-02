"""May this run begin? Much can change while it waits, so all is asked again."""

from core.api.connections.described import eyes_of
from core.api.connections.grant import grant_of
from core.api.nodes import settings
from core.api.request.forms import ALL, THE_WORKER
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.runs.load import automation_now, cannot_work, put_aside
from core.api.runs.outcome import Ended
from core.api.steps.inputs import NOT_THERE, connection_of


def may_begin(run):
    """-> (the Automation, its Settings, the trigger that began this run). Else the run ends, and Ended says why."""
    automation = automation_now(run.automation)
    if automation and automation.group == ALL and "node" in run.input:
        automation = automation_now(run.automation, about=run.input["node"])
    if automation is None or automation.rev != run.input.get("rev"): raise Ended("refused", "not_in_force")
    limits = settings.values(automation.group, fresh=True)
    why = cannot_work(automation, limits)
    if why: raise Ended("refused", why)
    return automation, limits, automation.triggers[run.input["trigger"]]


def still_for(automation, trigger, start):
    """-> {person, grant}: whom this run is for, and the id of the Grant they let it by; {} when its trigger goes by none. Whom the queue names is not
    believed: they are found again."""
    connection = trigger.get("grant") or (trigger.get("for_each") or {}).get("grant")
    if connection is None: return {}
    grant = for_whom(automation, start["node"], connection)
    if grant is None or grant["account"] != start.get("person", grant["account"]): raise Ended("refused", "grant_ended")
    return {"person": grant["account"], "grant": grant["id"]}


def for_whom(automation, node, connection):
    """The Grant of the one person whose own this Node is, by which they let this Automation act for them at this Connection now. None: nobody.

    It is their own when it is the Node of the person, or stands in the Group that is theirs alone."""
    with as_caller(THE_WORKER) as base: persons = {row.account for row in base.execute("SELECT account::text FROM core_grants_for(%s, %s)", (automation.run_as, [node]))}
    return grant_by(automation, persons.pop(), connection) if len(persons) == 1 else None


def grant_by(automation, person, connection):
    """The Grant by which this person lets this Automation act for them at this Connection now, or None. The Connection is found with their eyes, for the Automation may have no
    Right where it stands. When they do not see it either, nobody chose that nothing begins: its Keepers find why among its runs."""
    try: grant = grant_of(automation.acting(), person, connection_of(connection, {}, {"caller": eyes_of(person)}))
    except Refusal as no:
        if no.status not in NOT_THERE: raise
        put_aside(automation, "connection_unseen")
        return None
    return grant if grant and grant["state"] == "active" and grant["automation"] == automation.run_as else None
