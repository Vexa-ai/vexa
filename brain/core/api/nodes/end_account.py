"""The Account of a person ends, and what they wrote stays: they leave, or a Keeper of the whole Brain ends it for somebody who left.

No Group is left without a Keeper by it. Whoever ends the Account names one for each Group that needs another, from those who are in it already.
"""

from core.api.nodes.asked import id_of
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller


def who_could_keep(caller, person=None):
    """* Who could keep each Group that needs another Keeper first, one that was deleted too. -> {"person", "groups": [{"id", "could_keep": [ids]}], "names": {id: its name}}.
    Nobody could: then it needs none, but for «all», where somebody is asked in first. To anybody but the person themselves only a Group that stops
    the end is told, and «nobody» says that they can name nobody there. names: for the person themselves alone."""
    person = id_of(person or caller.account, "person")
    with as_caller(caller) as base: rows = base.execute('SELECT "group"::text, account::text, group_name, account_name FROM core_may_take_over(%s)', (person,))
    could, names = {}, {}
    for group, account, called, who in rows:
        could.setdefault(group, []).extend([account] if account else [])
        names |= {id: name for id, name in ((group, called), (account, who)) if name}
    return {"person": person, "groups": [{"id": group, "could_keep": could[group]} for group in sorted(could)], "names": names}


def end(caller, person=None, keepers=None):
    """* Ends it, and gives each of these Groups its Keeper, in one write. keepers: {Group: who keeps it from now on}. -> {"person", "ended": true}"""
    person = id_of(person or caller.account, "person")
    with as_caller(caller) as base: base.execute("SELECT core_end_account(%s, %s)", (person, keepers_of(keepers)))
    return {"person": person, "ended": True}


def keepers_of(said):
    """* What a request says of who keeps which Group from now on, or 400. -> {Group: who}"""
    if not isinstance(said or {}, dict): raise Refusal(400, "invalid", "keepers is {Group: who keeps it from now on}.")
    return {id_of(group, "keepers"): id_of(one, "keepers") for group, one in (said or {}).items()}
