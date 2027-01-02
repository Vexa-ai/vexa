"""Asking to be erased: seven days, during which one can take it back.

Whose Account it is, is always the caller's: nobody can ask for somebody else. The day that comes is erase.py's.
"""

from core.api.nodes.end_account import keepers_of
from core.api.request.forms import Caller
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller
from core.api.signin.signed import check_signature


def ask(caller, signed=None, keepers=None):
    """* Asks for it. `signed`: {content, signer, signature}, when the person says it with a key of their own: that stands in place of signing in again.
    keepers: {Group: who keeps it from now on}, as when an Account ends. -> {"state": "waiting", "due"}. Asked again, it gives the first day and moves nothing."""
    act = signed and _signed_by(caller, signed)
    with as_caller(Caller(caller.account, "erase") if signed else caller) as base:
        if signed: _note(base, caller, act)
        base.execute("SELECT core_ask_erase(%s)", (keepers_of(keepers),))
        return _state(base)


def state(caller):
    """* Is one asked for, and for which day. -> {"state": "none" | "waiting" | "under_way", "due": time or None, "needs_keepers": the Groups that need another Keeper first}"""
    with as_caller(caller) as base: return _state(base)


def take_back(caller):
    """* As if it had not been asked. Too late once it has begun: 409."""
    with as_caller(caller) as base:
        base.execute("SELECT core_take_erase_back()")
        return _state(base)


def _signed_by(caller, signed):
    act = check_signature(**signed)
    if act["act"] != "erase" or signed["signer"] != caller.account: raise Refusal(403, "not_signed", "This is not your own word that you want to be erased.")
    return act


def _note(base, caller, act):
    """In the same write, so one signature asks once."""
    said = {"hash": act["hash"], "act": "erase", "ops": 0, "relayed_by": caller.account}
    try: base.execute("SELECT core_note_signed(%s, %s)", (said, caller.account))
    except Refusal as no: raise Refusal(409, "already_done", "This was asked already.") if no.why == "taken" else no


def _state(base):
    [found] = base.execute("SELECT state, due FROM core_erase_of()")
    needs = [] if found.state == "under_way" else base.execute('SELECT "group"::text FROM core_erase_needs_keepers()')
    return {"state": found.state, "due": found.due and found.due.isoformat(), "needs_keepers": [group for group, in needs]}
