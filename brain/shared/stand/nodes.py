"""What the people of the stand wrote, and what happened to it. All of it is made up. A Fact looks as it does in shared/contracts/fact."""

from shared.contracts import examples
from shared.stand.people import id_of

AT = "2030-01-01T09:00:00Z"


def nodes() -> dict[str, dict]:
    """By name."""
    return {name: {"id": id_of(name), "owner": id_of("Anna"), "body": body} for name, body in _written()}


def facts() -> list[dict]:
    """One of each form the contract has, on Plan."""
    return [{"id": number, "node": id_of("Plan"), "by": id_of("Anna"), "at": AT, **one.value}
            for number, one in enumerate((one for one in examples.of("fact") if one.taken), 1)]


def _written():
    return [
        ("Plan", {"kind": "Note", "title": "Plan", "text": "Only Anna sees it."}),
        ("Handbook", {"kind": "Note", "title": "What we agreed on", "text": "All of Acme see it."}),
        ("Page", {"kind": "Note", "title": "Welcome", "text": "Everybody sees it."}),
        ("Long page", {"kind": "Note", "title": "Long page", "text": "One line more. " * 20_000}),
        ("Meeting", {"kind": "Talk", "title": "Example Works, Tuesday", "stage": "live"}),
        ("Notes job", {"kind": "Work", "stage": "waiting", "title": "Take notes"}),
        ("Page job", {"kind": "Work", "stage": "waiting", "title": "Bring this page up to date"}),
    ]
