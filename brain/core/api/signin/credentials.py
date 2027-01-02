"""Several ways in for one person: one is added, seen, or taken away.

The same address at two services is two people, until one of them adds the other here: an address passes from one person to another. What waited for the address
of a way that is added is theirs from then on, as at a first login.
"""

from core.api.request import transaction
from core.api.request.forms import Caller
from core.api.request.refusal import Refusal
from core.api.signin import admit, new_account, pressed
from core.api.signin.forms import Proved
from core.api.signin.host import Host


def may_add(caller: Caller) -> None:
    """Before they are sent to the service, and when they are back: whether they sign in again first, the database says, and refuses."""
    with transaction.as_caller(caller) as base: base.execute("SELECT core_sign_in_first('add_signin')")


def add_signin(host: Host, proved: Proved) -> dict:
    """Adds one more. Asks to sign in again, and not by a code: whoever adds a way in can come back by it for ever.

    The cookie of the person does not come with the way back from another site. So who asked was closed into what went with them."""
    asked = proved.asked_by
    if asked is None: raise Refusal(401, "sign_in", "You are signed out by now. Sign in, and add it once more.")
    caller = Caller(asked.account, "browser", fresh=pressed.signed_in_again(asked))
    may_add(caller)
    way = admit.way_of(proved)
    if way.kind != asked.way.kind: raise Refusal(403, "not_by_this_service", "This one is of another kind than yours, so it cannot be added.")
    way = admit.admitted(host, way, proved.trusted, asked.way.brought)
    behind = new_account.account_of_signin(way)
    if behind.account not in (None, asked.account): raise Refusal(409, "taken", "Somebody signs in with this already.")
    with transaction.as_caller(caller) as base:
        base.execute("SELECT core_add_signin(%s, %s)", (behind.key, way._asdict()))
    admit.WAYS.forget((asked.account, None))
    if proved.trusted: new_account.take_what_waited(asked.account, proved.address)
    return {"service": way.service, "address": way.address, "at": proved.at}


def ways_in(caller: Caller, account: str | None = None) -> list[dict]:
    """My ways in, so that I can choose one; those of somebody else for a Keeper of «all»."""
    with transaction.as_caller(caller) as base:
        rows = base.execute("SELECT key, way, since FROM core_ways_in(%s, NULL)", (account or caller.account,))
    return [{"way": kept.key, "service": kept.way.service, "address": kept.way.address, "since": kept.since} for kept in admit.kept_from(rows)]


def end_signin(caller: Caller, way: str, account: str | None = None) -> None:
    """Takes one away, and with it what came by it: the logins, at their next request, and the programs that were let in by it. Who may, and that they sign
    in again first, the database says. It keeps the last one, for without it nobody could come in as this person any more."""
    account = account or caller.account
    with transaction.as_caller(caller) as base: base.execute("SELECT core_end_signin(%s, %s)", (account, way))
    admit.WAYS.forget((account, None))
