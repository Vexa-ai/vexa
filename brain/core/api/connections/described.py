"""What a Connection is: the Node that describes a service, and what a Package says of it beside.

A Node says where the service is and what may be asked there. Never a key: that is at the Broker alone.
"""

import hashlib
import re
from datetime import timezone
from typing import NamedTuple

from core.api.language.check_value import CALL, INPUT, NAME
from core.api.nodes import find, in_force, read
from core.api.nodes.settings import value_of
from core.api.request.forms import Caller
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

EACH_ITS_OWN = "{org}"                                          # what stands for the host where each company has an address of its own at the service, as in shared/contracts/broker/broker.schema.json#then/properties/host/const
OPENED_BY = {"auth": "sign_in", "key_in": "key", "provider": "app"}     # a field of its body -> how it is opened. A Connection has exactly one of them
FIELD = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
MOST_CALLS = 32                                                 # of one Grant, as in shared/contracts/broker/broker.schema.json#grant/properties/calls/maxItems


class Connection(NamedTuple):
    id: str
    opens: str          # "sign_in": at the service itself; "key": one's own key; "app": one's own app at the service
    name: str           # by which the Broker knows it: for one's own it is the id
    title: str
    host: str
    owner: str
    body: dict

    @property
    def own(self) -> bool:
        """Somebody described it themselves. The others came with a Package, and are the same for everybody."""
        return self.opens != "sign_in"

    @property
    def signs_in_at(self) -> str | None:
        """Where the service asks the person who they are, as its Node says. The Broker takes only an address of the contract's list."""
        said = _dict(self.body.get("sign_in")) or _dict(_dict(self.body.get("credential")).get("oauth2"))
        return said.get("authorize")

    @property
    def each_its_own(self) -> bool:
        """Whoever connects it may say at which address they sign in."""
        return self.host == EACH_ITS_OWN


def connection_of(caller, id) -> Connection:
    """The one with this id, if the caller sees it and it has not ended. Where it holds a key that somebody gave they also need to be let use it."""
    node = read.get_node(caller, id, {"pieces": ["body"]})
    if node["kind"] != "Connection" or node.get("ended"): raise no_such()
    found = described(node)
    if found and found.own and not may_use(caller, found.id): raise no_such()
    if not found: raise Refusal(409, "refused", "This Connection does not say in one way how it is opened: by auth and a name, by key_in or by provider.")
    return found


def by_name(caller, name) -> Connection:
    """* The one a Package brought under this name. One that somebody else gave the same name is passed over."""
    where = {"op": "eq", "args": [{"op": "get", "args": ["record.name"]}, name]}
    nodes = [node for node in _all_nodes(caller, where) if node["trusted"]]
    found = described(nodes[0]) if len(nodes) == 1 else None
    if not found: raise no_such()
    return found


def described(node) -> Connection | None:
    """A Node as a Connection; None when it is none, or does not say in one way how it is opened."""
    body = node.get("body")
    if node["kind"] != "Connection" or node.get("ended") or not isinstance(body, dict): return None
    ways = [opens for field, opens in OPENED_BY.items() if field in body]
    if len(ways) != 1: return None
    [opens] = ways
    name = body.get("name") if opens == "sign_in" else node["id"]
    if not isinstance(name, str) or not NAME.fullmatch(name): return None
    title = body.get("title") or body.get("service") or body.get("provider") or name
    return Connection(node["id"], opens, name, str(title)[:80], str(body.get("host") or "")[:253], node["owner"], body)


def may_use(caller, id) -> bool:
    """* May they go out with the key that somebody gave this Connection? Where each signs in for themselves it is enough to see it."""
    return may(caller, "use", id)


def may(caller, act, node) -> bool:
    """* An act of the rules, about one Node: the database alone answers."""
    with as_caller(caller) as base: return base.execute("SELECT core_may(%s, %s)", (act, node))[0][0] == "yes"


def own_ones(caller, account) -> list[Connection]:
    """What this person described themselves."""
    return [found for found in all_of(caller) if found.own and found.owner == account]


def all_of(caller): return (found for found in map(described, _all_nodes(caller)) if found)


def eyes_of(account) -> Caller:
    """What this person sees, for a question that must be asked with their eyes and not with those of who came. It only looks: the database refuses every
    write. Nothing read by it is given on as it is."""
    return Caller(account, "browser", only_look=True)


def no_such() -> Refusal:
    """Not there, somebody else's, not given to this program: one answer for all."""
    return Refusal(404, "not_found", "There is no such Connection, or not for you.")


def _all_nodes(caller, where=None):
    """Page by page to the last: what others share with this caller stands among them, and could fill the first."""
    after = None
    while True:
        page = find.find(caller, "Connection", where=where, after=after, most=100)
        yield from page["nodes"]
        after = page.get("next")
        if not after: return


# ---- what a Package says beside: a declaration `account.first_grant` or `account.grant:<service>`

class Declared(NamedTuple):
    """What a Grant on this Connection is for, and who else may read by it. The page of this folder has the form."""
    connection: str             # its name
    automation: str             # the Account of the Automations a Grant lets act
    days: int
    calls: tuple                # what a Grant covers
    service: str | None         # whose number of a person stands in a Node, in the field <service>_user
    kind: str | None            # the Kind of the Nodes others may read through
    reads: dict                 # {call: {input: field of the Node}}: what others may ask
    files: dict                 # {call: {"bind": {input: field}, "value": input}}
    wakes: dict                 # {call: {"by": stream, "bind": …, "line": field, "finished": field}}: what says that there is more to read
    tied_by: str | None         # the kind of link between such a Node and the one a job follows
    gets: tuple                 # what the Brain will get, in words for the person


def declared_for(name) -> Declared | None:
    """What the Packages said of the Connection of this name. Malformed is as not said: then there is no Grant, and never a wider one."""
    return next((said for said in all_declared() if said.connection == name), None)


def days_of(found, declared) -> int:
    """How long a Grant on this Connection holds at most: the fewest of what its Package, the Connection and the Setting say."""
    return min(declared.days, found.body.get("grant_days") or declared.days, value_of("grant_days"))


def first_declared() -> Declared | None:
    """The one that everybody new is asked for."""
    return _declared(in_force.declared().get("account.first_grant"))


def all_declared() -> list[Declared]:
    said = in_force.declared()
    keys = [key for key in ("account.first_grant", *sorted(said)) if key in said and (key == "account.first_grant" or key.startswith("account.grant:"))]
    return [one for one in (_declared(said[key]) for key in dict.fromkeys(keys)) if one]


def as_text(time) -> str:
    """A time as every door of this folder and the Broker write it: 2030-01-31T09:00:00Z."""
    return time.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def short(*parts) -> str:
    """One short name for these, for what is used once and for a request that is sent again."""
    return hashlib.sha256("\n".join(map(str, parts)).encode()).hexdigest()


def _declared(said):
    if not isinstance(said, dict): return None
    calls, days = said.get("calls"), said.get("days")
    good = (_is(NAME, said.get("connection")) and isinstance(said.get("automation"), str) and type(days) is int and days >= 1
            and isinstance(calls, list) and 1 <= len(calls) <= MOST_CALLS and len(set(map(str, calls))) == len(calls)
            and all(_is(CALL, call) for call in calls))
    if not good: return None
    reads = {call: bind for call, bind in _dict(said.get("reader_calls")).items() if _is(CALL, call) and _binds(bind)}
    files = {call: file for call, file in _dict(said.get("bytes_calls")).items()
             if _is(CALL, call) and isinstance(file, dict) and _binds(file.get("bind")) and _is(INPUT, file.get("value"))
             and file["value"] not in file["bind"]}
    wakes = {call: wake for call, wake in _dict(said.get("wakes")).items()
             if call in reads and isinstance(wake, dict) and _is(CALL, wake.get("by")) and _binds(wake.get("bind"))
             and _is(FIELD, wake.get("line")) and _is(FIELD, wake.get("finished"))}
    gets = said.get("gets") if isinstance(said.get("gets"), list) else calls
    return Declared(said["connection"], said["automation"], days, tuple(calls), said.get("service"), said.get("kind"),
                    reads, files, wakes, said.get("tied_by"), tuple(str(one)[:200] for one in gets))


def _binds(bind): return isinstance(bind, dict) and 1 <= len(bind) <= 8 and all(_is(INPUT, name) and _is(FIELD, field) for name, field in bind.items())


def _is(form, value): return isinstance(value, str) and bool(form.fullmatch(value))


def _dict(value): return value if isinstance(value, dict) and len(value) <= 16 else {}
