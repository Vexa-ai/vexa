"""The forms that folders of the API hand to each other: who acts, a request, and what can be answered to it.

They stand here because every folder leans on this one. They hold values, and say of these what several folders ask.
"""

from typing import Any, Callable, NamedTuple


class Caller(NamedTuple):
    """Who acts, for transaction.as_caller, which hands the fields to core_act_as in this order. The words of `through` stand in core/sql/nodes."""
    account: str | None                 # None only with through "nobody"
    through: str
    group: str | None = None            # the Group they work in now
    until: str | None = None            # when what they may do is over
    fresh: bool = False                 # signed in again just now, by their own hand
    session: str | None = None          # the session of an agent
    automation: dict | None = None      # the cause of a write
    acts_for: str | None = None
    grant: str | None = None
    program: str | None = None          # with a job: the program that took it
    tool: str | None = None             # the Tool that acts
    only_look: bool = False             # the database refuses every write
    site: str | None = None             # with through "site": which Site its guest looks at. core/api/guests alone makes such a one

    @property
    def person(self) -> str | None:
        """Who is behind it: the person a program or an Automation acts for, else whoever calls. What is waited for, counted or connected is theirs."""
        return self.acts_for or self.account

    @property
    def judged(self) -> str | None:
        """Whose Rights count: for a program the person it acts for, for anybody else the caller. The database says the same (core_person). An Automation
        that acts for somebody still asks by its own Rights."""
        return self.acts_for if self.through == "program" else self.account


# The ids that every Brain has (core/sql/nodes)
ALL = "00000000-0000-0000-0000-000000000001"        # the Group of everybody, as in core/sql/nodes/caller.sql#core_all_group
WORKER = "00000000-0000-0000-0000-000000000002"     # the Brain's own Account, as in core/sql/nodes/caller.sql#core_worker_account
BROKER = "00000000-0000-0000-0000-000000000003"     # the Account that goes to outside services, as in core/sql/nodes/caller.sql#core_broker_account

NOBODY = Caller(None, "nobody")         # not signed in: sees no Node and writes nothing
SIGNING_IN = Caller(WORKER, "signin")   # before it is known who somebody is: reads and notes logins and keys, and nothing else
THE_WORKER = Caller(WORKER, "worker")   # the Brain's own work


class Request(NamedTuple):
    number: str                         # 16 signs, made by the server: by it a request is found in every log
    site: str                           # "main", "confirm" or "pages": the port it came to
    method: str
    host: str
    path: str
    query: dict[str, list[str]]
    headers: dict[str, str]             # names in small letters; of one that came twice the request is refused
    cookies: dict[str, str]
    body: bytes
    came_from: str                      # the caller's own network address, as edge said it
    inside: bool                        # it did not come through edge


class Page(NamedTuple):
    """An answer that is no JSON: a page, a file, or bytes that come piece by piece."""
    body: Any                           # bytes, or an iterator of bytes
    type: str
    status: int = 200
    headers: dict[str, str] | None = None
    cookies: tuple[str, ...] = ()


class Sent(NamedTuple):
    """Go on to another address."""
    to: str
    cookies: tuple[str, ...] = ()


class Open(NamedTuple):
    """An answer that stays open, its head not yet sent. Whoever takes it closes it."""
    begin: Callable[[str], None]        # sends the head, with this type
    write: Callable[[bytes], bool]      # False: the client is gone
    close: Callable[[], None]           # twice does no harm
