"""Whose Account it is; and the first time, when there is none yet.

A way in is who somebody is at one service. The database keeps which Account is behind it, found by a hash, and the way itself as it was at the
last login: by it one asks whether the person is still let in when only their program is there.
"""

import hashlib
import itertools
import re
import urllib.parse
import uuid
from typing import NamedTuple

from core.api.keys.token import DAY
from core.api.nodes import read, write
from core.api.request import again, fault, outside, transaction
from core.api.request.forms import SIGNING_IN, Caller
from core.api.request.refusal import Refusal
from core.api.signin import admit, provider
from core.api.signin.forms import Proved, Way


class Behind(NamedTuple):
    key: str                # by which the database finds this way in
    account: str | None     # None: nobody yet, or somebody who was erased since
    brought: bool           # only something that waited for their address had let them in
    before: str | None      # the id an Account made now must get, so that whoever came before the move is the same person after it


def account_of_signin(way: Way) -> Behind:
    """Whose it is. Someone who was erased comes back as a new person. Whoever goes onto the list of this Brain's own people keeps what they
    have. Whoever came off it and may still come in, as anybody may, begins anew: what they had as one of our own is not theirs to take along."""
    first, key = _first_id_before_the_move(way), key_of(way)     # asks for a Setting, so before the write is open
    with transaction.as_caller(SIGNING_IN) as base:
        kept = base.execute(BEHIND, (key, None)) if way.kind == "open" else []
        if kept and (kept[0].way or {}).get("kind") == "ours": key = _hash("off the list", key)
        for before in _ids_from(first):
            rows = base.execute(BEHIND, (key, before))
            if not rows: return Behind(key, None, False, before)
            account, last, ended = rows[0]
            if not ended: return Behind(key, account, bool((last or {}).get("brought")), before)
            if account != before: break
    return Behind(key, None, False, None)


def make_account(way: Way, behind: Behind, proved: Proved) -> str:
    """An Account, its own Group, and what Packages give; the first Keeper, if the Brain waits for this address. What waited for this
    address, an invitation or something shared, is theirs now. A guest gets no Group and no gifts, only what was shared.

    Asked at every login: a second time it only makes what is missing, such as the Group of a guest who is none any more."""
    make = "SELECT core_make_person(%s, %s, %s)", (behind.key, way._asdict(), behind.before)
    with transaction.as_caller(SIGNING_IN) as base:
        account = base.execute(*make)[0][0]
        # Whoever keeps the Brain is no guest, so now their own Group is made too.
        if proved.trusted and base.execute("SELECT core_first_keeper(%s, %s)", (account, proved.address))[0][0]: base.execute(*make)
    admit.WAYS.forget((account, None))
    if proved.trusted: take_what_waited(account, proved.address)
    _give(account)
    return account


def save_proved(account: str, proved: Proved, new: bool) -> None:
    """The address they proved, the name and the picture as the service has them, at every login; for a new one also where they came from.

    The address is a Fact the Brain says, and the newest holds (core_addresses_of). With several ways in, the one whose address is shown says the rest too. Another one
    fills only what is missing. An address is noted only when the service is trusted, for others act on it, and when it is theirs: somebody else may have proved it first."""
    with transaction.as_caller(Caller(account, "browser")) as base: shown = address_shown(base, account)
    another = shown in {kept.way.address for kept in admit.ways_of(account) if (kept.way.issuer, kept.way.subject) != (proved.issuer, proved.subject)}
    _show_on_the_person(account, proved, only_missing=another)
    page = _page_named(proved.to) if new else None
    with transaction.as_caller(SIGNING_IN) as base:
        if proved.trusted and not another and shown != proved.address and base.execute("SELECT core_account_at(%s)", (proved.address,))[0][0] == account:
            _note(base, account, did="address_proved", service=proved.service, address=proved.address)
        if page: _note(base, account, did="came_from", page=page)


def address_shown(base, account: str) -> str | None:
    """The address this person proved, as whoever sees them is told it. `base`: a write that is open."""
    return next((row.address for row in base.execute("SELECT address FROM core_addresses_of(%s::uuid[])", ([account],))), None)


def key_of(way: Way) -> str:
    """Who they are at which service, and nothing that may change: neither their address nor of which kind they are now."""
    return _hash("way in", way.issuer.split("://")[-1], way.subject)


BEHIND = "SELECT account, way, ended FROM core_account_behind(%s, %s)"
PEOPLE = uuid.UUID("5b0c1d8e-3f47-5a21-9e6d-2c8b7f4a1e90")
TIMES_ERASED = 1000         # only so that the search has an end: nobody was erased and came back so often


def _first_id_before_the_move(way):
    """Before the move nothing was written down about a way in: the id of an Account followed from it. The machine's setting `ids_from` holds
    what they all followed from. A Brain that was begun later has none, and its Accounts get new ids.
    It goes, and the setting with it, 180 days after the move: whoever had not signed in by then comes as somebody new."""
    begun = outside.outside().settings.get("ids_from")
    if not begun: return None
    service = provider.still_on(way.service, way.issuer)
    if way.service == "link": text = "%s:link:%s" % (begun, way.address)
    elif way.kind == "ours": text = "%s:%s" % (begun, way.subject)
    elif service and service.trusted: text = "open:%s:%s" % (begun, way.subject)
    else: text = "issuer:%s %s %s" % (begun, way.issuer, way.subject)       # two services may have the same name for two people
    return str(uuid.uuid5(PEOPLE, text))


def _ids_from(first):
    """Somebody who had been erased and came back got an id from the first one and a number."""
    yield first
    if first:
        for number in itertools.islice(itertools.count(2), TIMES_ERASED): yield str(uuid.uuid5(PEOPLE, "%s#%d" % (first, number)))


def take_what_waited(account, address):
    """In a write of its own. Somebody else may come in by that address; then it is theirs, and that stops nobody here."""
    try:
        with transaction.as_caller(SIGNING_IN) as base: base.execute("SELECT core_came_for(%s, %s)", (address, account))
    except Refusal as no:
        if no.why != "taken": raise


def _give(account):
    """What Packages give everybody. It stops no sign-in: what failed is tried again for a day, and at the next login."""
    try:
        if _given(account): return
    except Refusal as no: fault.say_fault("signin", no, None)
    again.do_later({"part": "signin", "key": account, "do": lambda: _given(account), "until": outside.outside().clock() + DAY})


def _given(account):
    """True when nothing is missing any more."""
    with transaction.as_caller(Caller(account, "browser")) as base:
        if base.execute("SELECT core_is_guest(%s)", (account,))[0][0]: return True
        rows = base.execute("SELECT said FROM core_give_new_account(%s)", (account,))
    return not any(row.said.startswith("refused") for row in rows)


def _show_on_the_person(account, proved, only_missing):
    """On the Node of the person, as they themselves. It is only how they are shown, so when it cannot be written they come in all the same."""
    person = Caller(account, "browser")
    said = {key: value for key, value in (("name", proved.name), ("picture", proved.picture)) if value}
    try:
        node = read.get_node(person, account, {"pieces": ["body"]})
        now = node["body"]
        if only_missing: said = {key: value for key, value in said.items() if not now.get(key)}
        if any(now.get(key) != value for key, value in said.items()):
            write.write(person, [{"op": "edit", "id": account, "rev": node["rev"], "change": {"fields": said}}])
    except Refusal as no: fault.say_fault("signin", no, None)


PAGE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")


def _page_named(to):
    """The one name in the address they began at: /<name> or /?ws=<name>. What it means only the Package knows whose page it is."""
    path, _, query = to.partition("?")
    parts = [part for part in path.split("/") if part]
    names = parts if parts else urllib.parse.parse_qs(query).get("ws", [])
    return names[0] if len(names) == 1 and PAGE.fullmatch(names[0]) else None


def _note(base, account, **what): base.execute("SELECT core_note_login(%s, %s)", (account, what))


def _hash(*parts): return hashlib.sha256("\0".join(parts).encode()).hexdigest()
