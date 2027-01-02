"""What is said in the open connections, and only this: the list of Tools is another one now.

Which Tools an agent has follows from what it has open, from its Groups, and from the Packages in force there. When one of those Nodes changes, the list is
made again, and the client hears of it only when it really came out otherwise.
"""

import hashlib
import json
from typing import NamedTuple

from core.api.nodes.in_force import packages_of
from core.api.nodes.whoami import who_am_i
from core.api.request.forms import ALL
from core.api.tools import list as tool_list
from core.api.tools import session

CHANGED = b"event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}).encode() + b"\n\n"


class Seen(NamedTuple):
    tools: str                      # the list as it was last, as a hash
    now: session.Now                # what was open then, and which job it was
    follows: frozenset              # the Nodes it follows from


def look(caller):
    """The list as it is now, and what to listen for so as to know when it may be another one."""
    me, now = who_am_i(caller), session.now_in(caller)
    groups = [group["id"] for group in me["groups"]]
    tools = json.dumps(tool_list.tools_for(caller), sort_keys=True, default=str).encode()
    follows = {me["account"]["id"], *groups, ALL, *(package.package for package in packages_of(caller, groups)), now.open, now.job}
    return Seen(hashlib.sha256(tools).hexdigest(), now, frozenset(follows - {None}))
