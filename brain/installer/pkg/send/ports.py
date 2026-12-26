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
    late: bool = False            # the answer of a write was lost, and this is a later look: what the write changed is not in it


class Refused(Exception):
    """The brain said no, and nothing was written. `reason` is brain-api.v1's word for it, `why` the brain's own sentence."""

    def __init__(self, reason, why):
        super().__init__(why)
        self.reason, self.why = reason, why


class NoAnswer(Exception):
    """No whole answer came. After a write it is not known whether it was done, and the sentence says so."""


class Brain(Protocol):
    def apply(self, request: dict) -> Answer:
        """POST /v1/apply (brain-api.v1), as the person signed in. Raises Refused or NoAnswer."""

    def read(self, key: str, ended: bool = False) -> dict | None:
        """The body of the operator's live record at a key, an ended one's too when asked: GET /v1/nodes?of=operator&key=<key>[&ended=1].
        install/kept.py asks for the packages' own: which version is in force, and which files a release was made from."""

    def ahead(self, keys: list[str]) -> None:
        """These keys will be read, of ended records too: a brain far away brings them together. Nothing is said of what is missing."""

    def every(self, kind: str, leads=None, beside: tuple[str, ...] = ()) -> list[dict]:
        """The bodies of the records of a kind that installed packages brought, none of them ended. What will be asked next can be said
        with it, for a brain far away: `leads`, from the package and release of each one installed the keys that will be read, and
        `beside`, the other kinds that will be."""

    def own(self, key: str) -> str:
        """The id of the record at a key in the names of whoever is signed in, whether it is there or not"""

    def called(self, records: list[str]) -> dict[str, dict]:
        """{id: {kind, name, title, email, key, label}, as far as it has them}, of the records with these ids that the person may see"""


class Browser(Protocol):
    def open(self, address: str) -> None:
        """Show this address to the person."""
