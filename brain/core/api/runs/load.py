"""Which Automations are in force?"""

import json
import threading
from typing import NamedTuple

from core.api.language.automation import check_automation, over_settings
from core.api.language.check_value import every_operation
from core.api.language.functions import NUMBER, is_a
from core.api.language.trigger import with_its_time
from core.api.nodes import settings
from core.api.nodes.read import get_node
from core.api.request.forms import THE_WORKER, Caller
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.runs.places import newest_change
from core.api.runs.queue import queue_run
from core.api.steps.for_a_person import by_grant
from core.api.steps.inputs import HEAD, NOT_THERE

IN_FORCE = "SELECT id, rev, body, at_group, scope, why, package_name, lies_in FROM core_automations_at(about => %s, one => %s)"
KEPT = {"at": None, "limits": {}, "automations": []}      # what was read last, up to which change, and with which Settings
LOCK = threading.Lock()                                     # the changes and the clock ask on threads of their own


class NotNow(Exception):
    """All Automations are switched off. What waits goes on waiting."""


class Automation(NamedTuple):
    id: str
    rev: int
    body: dict
    group: str              # where it is in force: a Group, or «all»
    scope: str | None       # the Collection it works in; None when its text names one that every person has for themselves
    why: str | None         # why it does not run, in the words of the database
    package_name: str | None        # the Package that brought it
    lies_in: str | None = None      # the one Group in which it lies beside where it stands

    @property
    def run_as(self): return self.body["run_as"]

    @property
    def triggers(self): return self.body["trigger"] if isinstance(self.body["trigger"], list) else [self.body["trigger"]]

    @property
    def through(self):
        """What its Steps act through, as steps/README.md has it."""
        return {"kind": "Automation", "id": self.id, "rev": self.rev, "package": None, "package_name": self.package_name}

    def acting(self, cause=None, group=None, by=None):
        """In whose name it reads and writes: its own Account, which can do no more than somebody let it. cause: that of a run, and group: the one that run works in. Without a Group
        it only looks whether something begins: the database lets it write nothing. by: {person, grant}, whose Grant it works by: then it works in the own Group of that
        person, and the database finds which that is."""
        looks = {"automation": self.id, "rev": self.rev, "item": self.id, "depth": 1}
        return Caller(self.run_as, "automation", automation=cause or looks, **(by_grant(by["person"], by["grant"]) if by else {"group": group}))

    def group_of(self, node):
        """The one Group in which it works on this Node without a Grant, as core/sql/work/README.md has it. None: in none, so it does not run. Where the Node stands it may
        not always hear; then it is where the Automation is in force."""
        stands = node.get("stands_in") or self.group
        if self.lies_in in (None, stands): return stands
        with as_caller(THE_WORKER) as base: return base.execute("SELECT core_narrower(%s, %s)", (stands, self.lies_in))[0][0]


def automations():
    """Those that can work. Each of the others is put aside, with a run that says why it did not begin; one that sees nothing where it works is told of too.

    They are read again only when a change may have moved one of them, or a Setting of their Group is another now. NotNow: all are switched off."""
    with LOCK:
        limits = {group: settings.values(group, fresh=True) for group in KEPT["limits"]}
        with as_caller(THE_WORKER) as base:
            newest = newest_change(base)
            moved = KEPT["at"] is None or KEPT["limits"] != limits or base.execute("SELECT core_moved(%s, %s)", (KEPT["at"], newest))[0][0]
            found = [_from_row(row) for row in base.execute(IN_FORCE, (None, None))] if moved else None
            if not _is_on(base): raise NotNow       # then each of them has a reason not to run, and none is put aside for it
        if found is not None:
            limits = {automation.group: settings.values(automation.group, fresh=True) for automation in found}
            reasons = [(automation, cannot_work(automation, limits[automation.group])) for automation in found]
            for automation, why in reasons:
                if why or sees_nothing(automation): put_aside(automation, why or "sees_nothing")
            KEPT.update(automations=[automation for automation, why in reasons if not why], limits=limits)
        KEPT["at"] = newest     # only now: when one could not be put aside, all is read again
        return KEPT["automations"]


def settings_for(node, said, limits):
    """What `said` reads when it is about this Node: a Setting of a Package as it holds for whom the Node is of. The Brain's own stay those of the Automation: `limits`."""
    if not any(one["op"] == "setting" for one in every_operation(said)): return limits
    return {**limits, **{key: value for key, value in settings.values(node, fresh=True).items() if "." in key}}


def automation_now(id, about=None):
    """This one as it is at this moment, or None: it is no longer in force. about: one from «all» is asked for the Group this Node stands in, whose
    Keepers may have switched it off for themselves. NotNow: all Automations are switched off."""
    with as_caller(THE_WORKER) as base:
        rows = base.execute(IN_FORCE, (about, id))
        if not _is_on(base): raise NotNow
    return _from_row(rows[0]) if rows else None


def put_aside(automation, why):
    """Once for each version and reason, because the same cause is queued once."""
    queue_run(automation.id, "aside/%d/%s" % (automation.rev, why), result={"state": "refused", "why": why})


def cannot_work(automation, limits):
    """Why it cannot, in one word, or None."""
    if automation.why: return "not_in_force"
    if check_automation(automation.body) or not all(is_a(NUMBER, with_its_time(one, limits).get("every", 1)) for one in automation.triggers): return "could_not_work"
    if over_settings(automation.body, limits): return "over_settings"
    return None


def sees_nothing(automation):
    """Its Account has no Right where it works, so no Node there ever begins it. By a Grant it sees what the person sees, and a clock alone needs to see nothing."""
    if not automation.scope or not any("grant" not in one and "on" in one for one in automation.triggers): return False
    try: get_node(automation.acting(), automation.scope, HEAD)
    except Refusal as no:
        if no.status in NOT_THERE: return True
        if no.status != 401: raise          # an Account that has ended is told of as the changes are read
    return False


def _from_row(row):
    id, rev, body, *rest = row
    return Automation(id, rev, json.loads(body), *rest)


def _is_on(base):
    """Asked beside the Automations, and never remembered: a minute late, all that waits would be refused."""
    return base.execute("SELECT value FROM core_settings_seen(NULL, 'worker_on')")[0].value
