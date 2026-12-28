"""What the API reaches outside itself, and the one value that names it: the broker, the sign-in provider, the open web, the database's
connections.

Nothing else in core/api opens a connection. server/wiring.py names the real ones (server/outside.py) at start; a test names a stand-in
(fakes.py) and needs no network."""

from typing import Any, Mapping, NamedTuple, Protocol


class Door(Protocol):
    """HTTP straight to the address each request names: it binds no address of its own. The broker and the sign-in provider are two
    slots of one such door in a deployment, kept apart only so a test can stand in for one of them."""

    def open(self, request: Any, timeout: float) -> Any:
        """One request (urllib.request.Request), sent straight to its address: no proxy, no redirect followed. The answer is open, read by
        who asked and closed by them; a status of 300 and up is raised as urllib.error.HTTPError."""


class OpenWeb(Protocol):
    """The public internet, read only. What may be read is decided before it is asked (request/context.py and its callers)."""

    def addresses(self, host: str) -> list[str]:
        """Every address the name stands for at this moment, sorted. OSError when it stands for none."""

    def get(self, address: str, host: str, target: str, headers: Mapping[str, str], timeout: float, sockets: list) -> tuple[int, dict[str, str], Any]:
        """One GET over TLS to exactly this address, the certificate checked for the host: (status, headers by lower-case name, a reader).
        No second look at the name, no redirect followed. The open socket is added to `sockets`, for a caller that keeps a deadline."""


class Database(Protocol):
    """Connections to Postgres. Who acts is said in request/transaction.py, never here."""

    def pool(self, dsn: str, least: int, most: int, options: dict, made: Any) -> Any:
        """The process's pool of connections; made(connection) is called with each new one."""

    def connect(self, dsn: str, **options: Any) -> Any:
        """One connection outside the pool, each statement its own transaction."""


class Wired(NamedTuple):
    """Everything outside, in one value."""
    broker: Door
    sign_in: Door
    open_web: OpenWeb
    database: Database


_wired: Wired | None = None


def use(wired: Wired) -> None:
    """Names what is outside from here on: said once at start, and by a test for its stand-ins"""
    global _wired
    _wired = wired


def instead(**some: Any) -> Wired:
    """These in place of the ones in use, the others as they are; answers what was in use, for use() to put back"""
    was = wired()
    use(was._replace(**some))
    return was


def wired() -> Wired:
    """What is in use. Asked for before the start it is a fault of ours, said as one"""
    if _wired is None: raise RuntimeError("the API reached outside itself before ports.use() named what is there")
    return _wired
