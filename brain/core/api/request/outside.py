"""What the API needs from outside: the database, the Broker, a sign-in service, the internet, the clock, chance; and its settings and keys.

Only the shape of each stands here. The server puts the real ones in at its start, a test puts in stand-ins and needs no network.
Nothing but the server opens a connection or reads the environment. Files of keys are read by keys/our_keys.keys_from, which the server calls.
"""

from datetime import datetime, timezone
from typing import Any, Callable, ContextManager, Mapping, NamedTuple, Protocol


class Database(Protocol):
    """What it gives is a Connection of shared/postgres that keeps its questions planned."""

    def connection(self, seconds: float) -> ContextManager[Any]:
        """A free connection of the pool, given back at the end of the `with`. postgres.NoConnection when the database is not there, a Refusal `busy` when none came free in time."""

    def own_connection(self) -> Any:
        """One connection that is not of the pool, straight to the database and past any pooler: a lock is held on it. Each statement is a write
        of its own (autocommit) where none was opened, and it breaks by itself when nobody answers at the other end for half a minute."""


class Service(Protocol):
    def open(self, request: Any, timeout: float) -> Any:
        """One urllib.request.Request, straight to its address: no proxy, no redirect followed. The answer is open; whoever asked closes it.
        A status of 300 and more is raised as urllib.error.HTTPError."""


class Web(Protocol):
    """The internet, for reading. What may be read is decided before, in open_web.py."""

    def addresses(self, host: str) -> list[str]:
        """Every address this name stands for now. OSError: none."""

    def get(self, address: str, host: str, target: str, headers: Mapping[str, str], seconds: float,
            hold: Callable[[Any], None]) -> tuple[int, dict[str, str], Any]:
        """One GET to exactly this address, the certificate checked for the host: status, headers by their small names, something to read from.
        The name is not looked up again. Each socket goes to `hold` as soon as it is there, that of TLS before its handshake: `hold` shuts it when
        the time is over, at once or later, and closes it at the end."""


class Outside(NamedTuple):
    """A test names what it needs and leaves out the rest."""
    database: Database = None
    broker: Service = None
    sign_in: Service = None
    web: Web = None
    clock: Callable[[], float] = None       # seconds since 1970
    chance: Callable[[int], bytes] = None   # so many bytes nobody can guess
    settings: Mapping[str, Any] = {}        # the values of start.SETTINGS, by name
    keys: Any = None                        # what keys/our_keys.keys_from gave


_in_use: Outside | None = None


def use(what: Outside) -> None:
    """Says what is outside, once at the start."""
    global _in_use
    _in_use = what


def outside() -> Outside:
    if _in_use is None: raise RuntimeError("something outside was asked for before outside.use() said what there is")
    return _in_use


def this_moment() -> datetime: return datetime.fromtimestamp(outside().clock(), timezone.utc)
