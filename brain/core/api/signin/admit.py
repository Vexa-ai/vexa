"""Who is let in. The list is seen and changed only by Keepers of the Brain.

There are two kinds of people: this Brain's own, on a list, whose domain the service itself confirms; and those it is open to. Of which kind
somebody is, is asked anew at each sign-in (README.md).
"""

import re
from typing import NamedTuple

from core.api.keys.token import Token
from core.api.nodes.settings import value_of
from core.api.request import remembered, transaction
from core.api.request.forms import SIGNING_IN
from core.api.request.refusal import Refusal
from core.api.signin import provider
from core.api.signin.forms import KeptWay, Proved, Way
from core.api.signin.host import Host


def way_of(proved: Proved) -> Way:
    """By which way they come, and of which kind that makes them. It lets nobody in."""
    way = Way("open", proved.service, proved.issuer, proved.subject, proved.address, proved.domain)
    return way._replace(kind="ours") if proved.service == "link" or _is_ours(way, proved.trusted) else way


def admitted(host: Host, way: Way, trusted: bool, brought: bool) -> Way:
    """By a list, by a domain, by an invitation, by something shared with this address, or everybody. `brought`: something that waited let
    them in before, and that holds for as long as their Account lives."""
    if way.service == "link": return way
    if _service_for(way):
        if way.kind == "ours": return way
        if _opens_to_others(host, trusted) and ADDRESS.fullmatch(way.address):
            if _is_open_to(way): return way
            if not _at_our_domain(way.address) and (brought or trusted and _waits_for(way.address)): return way._replace(brought=True)
    raise Refusal(403, "not_let_in", "This Brain is not open to %s. If you have another account, choose it instead." % way.address)


def still_admitted(host: Host, account: str, way: Way | None) -> bool:
    """Asked with every request, so that whoever is taken off a list, and whose service is switched off, is out within seconds; and whose way in
    was taken away."""
    return way is not None and _is_open_still(host, way) and kept_way(account, way) is not None


def person_still_admitted(host: Host, account: str, program: str | None = None) -> bool:
    """The same for a person who is not there themselves, but whose program asks: by the way they had come in by when they let it in."""
    return any(_is_open_still(host, kept.way) for kept in ways_of(account, program))


def person_still_there(host: Host, key: Token) -> bool:
    """Whether the person this key acts for is still let in. Asked with every request that comes with a key: whoever is taken off the list stops all of
    theirs as fast as their browser. A program, and a job it took, is judged by the way in it was let in by; an installer has none of its own, so by any.
    A key of the machine and a job that an agent beside the core took may also be for an Account that never signed in. The Broker and the agent act for no person."""
    if key.account is None: return key.kind == "agent"
    if key.kind == "broker": return True
    if key.kind == "machine" or key.kind == "job" and not key.by: return account_still_admitted(host, key.account)
    return person_still_admitted(host, key.acts_for or key.account, key.by)


def account_still_admitted(host: Host, account: str) -> bool:
    """The same for whoever acts by what was given to them on the machine or for one job. Who never signed in has no way in to be judged by, and is let on:
    the Worker, and an Account made for a program of one's own."""
    return not _kept(account, None).any or person_still_admitted(host, account)


def ways_of(account: str, program: str | None = None) -> list[KeptWay]:
    """All their ways in; with a program, only the one it was let in by."""
    return _kept(account, program).ways


def kept_from(rows) -> list[KeptWay]:
    """What the database gave. One that says too little for the code of today lets nobody in."""
    return [KeptWay(row.key, way, int(row.since.timestamp())) for row in rows if (way := way_from(row.way))]


def kept_way(account: str, way: Way) -> KeptWay | None:
    """This one among theirs. When it is not among those remembered it may have been added just now, so then the database is asked."""
    for _ in range(2):
        for kept in ways_of(account):
            if (kept.way.issuer, kept.way.subject) == (way.issuer, way.subject): return kept
        WAYS.forget((account, None))
    return None


def way_from(kept: dict) -> Way | None:
    """A way that was kept, read by the fields it has. None: it was kept by a release that knew too little of it."""
    try: return Way(**{name: kept[name] for name in Way._fields if name in kept})
    except TypeError: return None


class Kept(NamedTuple):
    ways: list[KeptWay]
    any: bool               # also one that says too little for the code of today


WAYS = remembered.Memory(15)        # (Account, program or None) -> Kept. The lists are Settings, which are fresh within seconds too
ADDRESS = re.compile(r"[^@\s\x00-\x1f\x7f]{1,64}@[a-z0-9-]+(\.[a-z0-9-]+)+")


def _kept(account, program):
    kept = WAYS.get((account, program))
    if kept is None:
        with transaction.as_caller(SIGNING_IN) as base: rows = base.execute("SELECT key, way, since FROM core_ways_in(%s, %s)", (account, program))
        kept = Kept(kept_from(rows), bool(rows))
        WAYS.keep((account, program), kept)
    return kept


def _is_open_still(host, way):
    if way.service == "link": return provider.by_link(way.address)
    service = _service_for(way)
    if service is None: return False
    if way.kind == "ours": return _is_ours(way, service.trusted)
    return _opens_to_others(host, service.trusted) and (way.brought or _is_open_to(way))


def _opens_to_others(host, trusted):
    """A yes is worth as much as the word on who said it: so on the host of the confirm page the service must be the trusted one."""
    return host.name == "main" or trusted


def _service_for(way):
    """The service they came by, while it is on. One with domains of its own sends only people of these, whoever they are."""
    service = provider.still_on(way.service, way.issuer)
    if service and service.domains:
        domain = _domain_of(way.address)
        if domain not in service.domains or service.domain_claim and way.domain != domain: return None
    return service


def _is_ours(way, trusted):
    """An address in one of our domains is not enough: anybody may open an account with it at a service. The service itself must say that the
    domain is theirs."""
    domain = _domain_of(way.address)
    return trusted and way.domain == domain and domain in _list("own_domains") and way.address in _list("own_people")


def _is_open_to(way):
    """A service with domains of its own is open to all of these, whoever else may come in."""
    service = provider.still_on(way.service, way.issuer)
    if service and service.domains: return True
    if _at_our_domain(way.address): return False
    return value_of("let_in") == "everybody" or value_of("let_in") == "invited" and way.address in _list("invited")


def _at_our_domain(address):
    domain = _domain_of(address)
    return any(domain == ours or domain.endswith("." + ours) for ours in _list("own_domains"))


def _domain_of(address): return address.rpartition("@")[2]


def _list(key):
    """In small letters, as a service's word on an address is read: a Keeper may have written it otherwise."""
    return {one.strip().lower() for one in value_of(key)}


def _waits_for(address):
    """An invitation, something shared, or a Group that waits for its Keeper: so the first Keeper of a new Brain gets in, who is on no list yet."""
    with transaction.as_caller(SIGNING_IN) as base: return base.execute("SELECT core_waits_at(%s)", (address,))[0][0]
