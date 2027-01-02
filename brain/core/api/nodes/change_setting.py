"""The Settings for an agent: it reads those its person may see, and asks for a change. The page of the yes shows the change by the same doors, and makes it.

    an agent asks ──> it waits (yes.py) ──> the person sees the old value and the new one, and says yes ──> it is set
"""

import json
from typing import Any, NamedTuple

from core.api.nodes import settings
from core.api.nodes.asked import id_of, refuse
from core.api.nodes.once import once
from core.api.request.forms import ALL
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller


class Now(NamedTuple):
    """A Setting before the change that is asked for."""
    at: str                 # where it is set: the Group, the Account, or «all»
    value: Any
    usual: Any
    says: str
    risks: str              # money, opens, wall, deletes or none
    set_at: str | None      # None: nothing is set there, and `value` is what holds all the same

    def seen(self):
        """What a yes holds for."""
        return {"value": self.value, "set_at": self.set_at}


def read(caller, at=None):
    """* -> {at, settings: [as get_settings gives them]}. at: a Group, `all`, or left out: the person themselves."""
    at = _place(caller, at)
    with as_caller(caller) as base:
        return {"at": at, "settings": settings.lines(base, at)}


def look(caller, asked):
    """* How it stands now. asked: {key, value or take_back, at?, for?}, as the Tool takes them. Refused is what the person could not do either."""
    with as_caller(caller) as base:
        return _look(base, caller, asked)


def is_there(now, asked):
    """* Nothing would change: this very value stands there, or there is none to take back."""
    own = now.set_at == now.at
    return not own if asked.get("take_back") else own and now.value == asked["value"]


def make(caller, asked, request=None, sent=None, seen=None, first=None):
    """* Makes the change. -> {key, at, was, value?, again?}. seen, first: from the page of the yes: what the person saw, and what notes their yes in the same write."""
    def do(base, turn):
        now = _look(base, caller, asked)
        if seen is not None and now.seen() != seen:
            raise Refusal(409, "changed", "Somebody set it since this was asked. Ask again.")
        if first:
            first(base)
        settings.put(base, asked["key"], asked.get("value"), now.at, asked.get("take_back", False), asked.get("for"))
        return [{"key": asked["key"], "at": now.at, "was": now.value, **({} if asked.get("take_back") else {"value": asked["value"]})}]
    done = once(caller, do, request, sent)
    settings.forget()
    return {**done["results"][0], **({"again": True} if "again" in done else {})}


def _look(base, caller, asked):
    at, take_back = _place(caller, asked.get("at")), asked.get("take_back", False)
    whom = None if asked.get("for") is None else id_of(asked["for"], "for")
    if take_back == ("value" in asked):
        raise refuse("say the new value, or take_back: one of the two")
    [row] = base.execute("SELECT value, usual, says, risks, set_at FROM core_setting_before(%s, %s::jsonb, %s, %s)",
                         (asked["key"], None if take_back else json.dumps(asked["value"]), at, whom))
    return Now(at, *row)


def _place(caller, at):
    """Where it is set. For a program that is the person it acts for."""
    return caller.judged if at is None else ALL if at == "all" else id_of(at, "at")
