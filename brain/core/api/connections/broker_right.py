"""May the Broker read this Connection of one's own, by which it keeps a key, and with which Group its owner shares it.

The Broker only sees: what it could change would outlive an erase of the owner. It drops a key by itself when it can no longer read what the key is for.
In which Group of the owner's own it reads, the database says (core/sql/access/grants.sql).
"""

from core.api.connections.broker import in_seconds
from core.api.connections.described import eyes_of, own_ones
from core.api.nodes import read, whoami
from core.api.nodes.find import people
from core.api.nodes.once import once
from core.api.nodes.settings import value_of
from core.api.nodes.write import write
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller


def broker_may_read(caller, connection) -> bool:
    """Lasting, and so connected: it is given for good only once the key worked."""
    with as_caller(caller) as base: return base.execute("SELECT core_broker_reads(%s)", (connection,))[0][0]


def let_broker_try(caller, connection, first):
    """For the time of one try. first(base): what must be true in that same write."""
    until = in_seconds(2 * 60 * value_of("connect_minutes"))            # twice: the person may use up all of theirs, and the Broker reads after that
    _let_read(caller, connection, until, first)


def keep_connected(caller, found, group):
    """It works. Now the Broker may read it for good, and the Group that was chosen may use it, in the place of the one the page showed as chosen.

    The Broker keeps one key for one host, and has just dropped that of an older Connection to the same: so that one is connected no more. Of an app of
    one's own the Node says no host, only the provider, and that has one."""
    _let_read(caller, found.id)
    before, _ = shown_as_shared(caller, found.id)
    moves = [("unlink", before)] * (before not in (None, group)) + [("link", group)] * bool(group)
    if moves: write(caller, [{"op": op, "src": found.id, "dst": other, "kind": "lies_in"} for op, other in moves])
    for older in own_ones(caller, caller.account):
        if older.id != found.id and _goes_to(older) == _goes_to(found) and broker_may_read(caller, older.id):
            broker_may_not(caller, older.id)


def _let_read(caller, connection, until=None, first=None):
    """until: None, for good."""
    def let(base, turn):
        if first: first(base)
        base.execute("SELECT core_let_broker_read(%s, %s)", (connection, until))
    once(caller, let)


def _goes_to(connection): return connection.opens, str(connection.body.get("provider") or connection.host).lower()


def broker_may_not(caller, connection, only_tried=False):
    """only_tried: what was given for a try ends, and it stays connected if it was."""
    once(caller, lambda base, turn: base.execute("SELECT core_broker_reads_no_more(%s, %s)", (connection, only_tried)))


def shared_with(caller, connection) -> list[str]:
    """The Groups of people it lies in: not the owner's own, where it stands, nor those where the Broker reads it."""
    links = read.get_node(caller, connection, {"pieces": ["links"], "links": {"kind": "lies_in"}})["links"]
    for_work = {group["id"] for group in whoami.who_am_i(caller)["groups"] if group["for_work"]}
    return [link["id"] for link in links if link["way"] == "out" and link["id"] in for_work]


def shown_as_shared(caller, connection) -> tuple[str | None, list[str]]:
    """-> (the Group that stands chosen on the page, the names of the others it is shared with). The page lets one be chosen, and what is saved there changes that
    one alone. So the page names the others, and they stay."""
    shared = shared_with(caller, connection)
    if not shared: return None, []
    named = {group["id"]: group.get("name", "").strip()[:80] for group in whoami.who_am_i(caller)["groups"]}
    chosen = next((id for id, _ in groups_to_share_with(caller.account) if id in shared), None)
    return chosen, [named[id] or "a Group without a name" for id in shared if id != chosen]


def groups_to_share_with(account) -> list[tuple[str, str]]:
    """[(id, name)]: the Groups for work this person is in with somebody else. One that a Package brought is none: whom it lets in is no choice of the people in it."""
    eyes = eyes_of(account)
    groups = {group["id"]: group["name"].strip()[:80] for group in whoami.who_am_i(eyes)["groups"] if group["for_work"] and group.get("name", "").strip()}
    return sorted(((id, name) for id, name in groups.items() if _others_in(eyes, id)), key=lambda group: group[1])


def group_named(account, group) -> str | None:
    """Its name, when it is one of those. Refuses any other."""
    if group is None: return None
    name = dict(groups_to_share_with(account)).get(group)
    if not name: raise Refusal(400, "invalid", "This cannot be set: this is not a Group of yours to share with.")
    return name


def _others_in(eyes, group):
    return any(person["id"] != eyes.account for person in people(eyes, group=group, most=2)["people"])
