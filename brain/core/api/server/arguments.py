"""What was said in an address or in a body, by its names.

In an address each argument stands under the name it has at the door that is asked: a text as it is, a list with commas between, everything else as JSON.
In a body it is one JSON object. `in` is `within` there, because Python keeps that word for itself. A name that a door does not have is refused.
"""

import json

from core.api.nodes.asked import whole
from core.api.request.refusal import Refusal


def query_of(asked, texts="", lists="", values="") -> dict:
    """The question of an address, by the names it may have."""
    found = {}
    for name, given in asked.request.query.items():
        if len(given) != 1 or name not in " ".join((texts, lists, values)).split(): raise invalid("%s is not asked here, or it stands there twice." % name)
        if name in texts.split(): value = given[0]
        elif name in lists.split(): value = [part for part in given[0].split(",") if part]
        else:
            try: value = json.loads(given[0])
            except (ValueError, RecursionError): raise invalid("%s is JSON." % name) from None
        found["within" if name == "in" else name] = value
    return found


def body_of(asked, names=None) -> dict:
    """The body, one JSON object. `names`: what may stand in it."""
    try: body = json.loads(asked.request.body or b"{}")
    except (ValueError, RecursionError): raise invalid("The body is not JSON.") from None
    if not isinstance(body, dict): raise invalid("The body is one JSON object.")
    strange = names and sorted(set(body) - set(names.split()))
    if strange: raise invalid("The body has %s, not %s." % (names.replace(" ", ", "), ", ".join(strange[:5])))
    return body


def need(given: dict, *names) -> list:
    """These, or 400."""
    missing = [name for name in names if given.get(name) is None]
    if missing: raise invalid("Say %s." % ", ".join(missing))
    return [given[name] for name in names]


def invalid(why) -> Refusal: return Refusal(400, "invalid", why)


def start_of(asked, how):
    """From which byte: the header Range of a player, else what the address says."""
    begins = asked.request.headers.get("range", "").removeprefix("bytes=").partition("-")[0]
    return int(begins) if begins.isdecimal() else whole(how.get("start"), "start", 0, 2**53, 0)
