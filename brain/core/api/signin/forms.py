"""The forms that the files of this folder, and those who call it, hand to each other. They hold values and do nothing."""

from typing import NamedTuple


class Way(NamedTuple):
    """How somebody came in. It stays with their login, so that each request can ask whether this way is still open to them."""
    kind: str               # "ours": on the list of this Brain's own people; "open": came because it is open to them
    service: str            # "link" when it was a link
    issuer: str             # the service by its own name. `service` is only our word for it
    subject: str            # who they are there. An address may pass to another person, this does not
    address: str
    domain: str | None      # the domain the service said is theirs
    brought: bool = False   # only something that waited for their address let them in


class KeptWay(NamedTuple):
    """A way in as the database keeps it for an Account."""
    key: str                # by it the person names it, when they take it away
    way: Way                # as it was at the last login by it
    since: int


class Login(NamedTuple):
    """A person signed in in one browser. It is closed into its cookie and written down nowhere."""
    id: str
    account: str
    way: Way
    at: int                     # when they signed in, written once and never worked out
    again: bool                 # then they proved themselves anew
    by_code: bool               # it began with a code, and is over with the login that said yes to it
    approved_by: str | None     # the id of that login
    until: int                  # one begun by a code is never prolonged: it ends no later than the one that said yes would have then
    renewed: str | None = None  # the cookie to send, when it was prolonged just now

    @property
    def address(self) -> str: return self.way.address

    @property
    def service(self) -> str: return self.way.service


class Proved(NamedTuple):
    """What a service proved about whoever came back. A link proves an address in the same way."""
    service: str
    issuer: str
    subject: str
    address: str            # in small letters, always confirmed by the service
    trusted: bool           # its word on an address also counts for others
    domain: str | None
    name: str | None
    picture: str | None
    again: bool             # they proved themselves anew, just now
    at: int
    why: str                # "signin", "again", "add" or "program": what they went for
    to: str                 # the page of ours to go on to
    keep: dict              # what round_trip.send_to was given to keep
    asked_by: Login | None  # who was signed in when they left; None too when that login has ended since
    cookies: tuple[str, ...] = ()   # they take away what went along on the way there. They go with the answer


class In(NamedTuple):
    """Somebody was let in."""
    login: Login
    cookies: tuple[str, ...]
    new: bool               # they had no Account here before
    to: str                 # a page of ours


class Pressed(NamedTuple):
    """A person pressed a button on a page of ours. Whoever does what they pressed asks core_use_once(once, until) first of all in that same
    write, and at "no" writes nothing: 409 `already_done`."""
    login: Login
    what: dict              # exactly what the page showed
    once: str
    until: str
