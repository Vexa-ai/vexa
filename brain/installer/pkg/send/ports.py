"""What sending needs from outside: a brain, and a browser to sign in with."""

from dataclasses import dataclass
from typing import Protocol

NAMING = ("name", "title", "email", "key", "label")      # what a record calls itself by, the first it has


@dataclass(frozen=True)
class Answer:
    """What the brain says a request does, or did: `apply_answer` of brain-api.v1. Each part answers a question."""
    digest: str                   # of this answer; a write is asked for by it
    changes: tuple[dict, ...]     # {package, key, change: new | changed | gone}
    access: tuple[dict, ...]      # {who, may, record, moves: gains | loses}
    fit: tuple[dict, ...]         # {kind, records, misfits, why}: records people already have, against the new kinds
    in_the_way: tuple[dict, ...]  # {package, what, name, why}: with any of these, nothing can be written
    marked: tuple[dict, ...] = () # {package, record, stage, why}: records people have that did not fit, and the stage each moves to; "passed by" stays
    do_not_run: tuple[dict, ...] = ()    # {key, why}: the automations that do more than one brought to a group may
    used_below: tuple[dict, ...] = ()    # {package, packages}: how many packages in groups below still use one that ends
    late: bool = False            # the answer of a write was lost, and this is a later look: what the write changed is not in it


class Refused(Exception):
    """The brain said no, and nothing was written. `reason` is brain-api.v1's word for it, `why` the brain's own sentence,
    `places` the groups it asks to choose from."""

    def __init__(self, reason, why, places=()):
        super().__init__(why)
        self.reason, self.why, self.places = reason, why, tuple(places)


class NoAnswer(Exception):
    """No whole answer came. After a write it is not known whether it was done, and the sentence says so."""


class Brain(Protocol):
    at: str | None                # the group where packages come into force, and in every group inside it; None: for everyone

    def apply(self, request: dict) -> Answer:
        """POST /v1/apply (brain-api.v1), as the person signed in. Raises Refused or NoAnswer."""

    def read(self, key: str, ended: bool = False, here: bool = False) -> dict | None:
        """The body of the live record that packages left at a key, an ended one's too when asked: GET /v1/nodes?of=<whose>&key=<key>[&ended=1].
        For everyone it is the operator's. At a group it is that group's, else the nearest one above it that has one; `here`: that group's
        only. install/in_force.py asks for the packages' own: which version is in force, and which files a release was made from."""

    def ahead(self, keys: list[str]) -> None:
        """These keys will be read, of ended records too: a brain far away brings them together. Nothing is said of what is missing."""

    def every(self, kind: str, leads=None, beside: tuple[str, ...] = (), here: bool = False) -> list[dict]:
        """The bodies of the records of a kind that installed packages brought, none of them ended. At a group those above it count too, and
        of a package that is in force at several the nearest; `here`: that group's only. What will be asked next can be said with it, for a
        brain far away: `leads`, from the package and release of each one installed the keys that will be read, and `beside`, the other
        kinds that will be."""

    def own(self, key: str) -> str:
        """The id of the record at a key in the names of whoever is signed in, at a group in its own, whether it is there or not"""

    def called(self, records: list[str]) -> dict[str, dict]:
        """{id: {kind, name, title, email, key, label}, as far as it has them}, of the records with these ids that the person may see"""


class Browser(Protocol):
    def open(self, address: str) -> None:
        """Show this address to the person."""
