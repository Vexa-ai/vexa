"""Why it was not connected when the person came back from the service: a sentence for them, and a line for the log."""

import urllib.parse

from core.api.request import fault
from core.api.signin.host import own_path

# The address of the page carries the word, and the page shows our sentence. So nobody can have it say something else by a link.
SAYS = {"said_no": "You said no there. Press the button if you want it after all.",
        "not_all": "A permission it needs was not given there. Press the button once more, and leave every box ticked.",
        "another_account": "That was another account there than the one this needs. Press the button once more, and sign in with that one.",
        "no_answer": "No answer came in time. Press the button once more in a minute.",
        "refused": "The service did not let it be connected. Press the button once more, and leave every box ticked that it shows."}

# The word of the service, or of the Broker -> ours.
KNOWN = {"access_denied": "said_no", "consent_refused": "said_no", "scope_missing": "not_all", "account_mismatch": "another_account"}


def why_not(brought, status, done) -> str:
    """The Broker answered, but not that it is connected. -> a word of SAYS. brought: what the service sent the person back with."""
    word = done.get("reason") or brought.get("error")
    fault.say_no("connect", status, word)
    if status >= 500: return "no_answer"
    return KNOWN.get(brought.get("error")) or KNOWN.get(word) or "refused"


def silent_there(no) -> str:
    """Nobody answered."""
    fault.say_fault("connect", no, None)
    return "no_answer"


def page_after(connection, back, why=None) -> str:
    """* Once it is connected, to the page one came from. Else to the page of the Connection, which says why not and where one can try again; `back` goes along."""
    return back if back and not why else page_of(connection, back, why=why)


def page_of(connection, back, **more) -> str:
    """* The address of the page of a Connection. An address that is too long to come back to goes without `back`."""
    said = {name: value for name, value in {**more, "back": back}.items() if value}
    address = "/connect/%s" % connection + ("?" + urllib.parse.urlencode(said) if said else "")
    return address if own_path(address) or not back else page_of(connection, None, **more)
