"""In the examples of the database `$Anna` stands for an id. Here one becomes the other."""

from datetime import datetime, timedelta, timezone

from shared.stand import nodes, people


def names() -> dict[str, str]:
    """What `$` and a name stand for."""
    now = datetime.now(timezone.utc)
    return {**{name: people.id_of(name) for name in nodes.nodes()}, **{name: one["id"] for name, one in people.accounts().items()},
            "in a minute": (now + timedelta(minutes=1)).isoformat(), "in a year": (now + timedelta(days=365)).isoformat()}


def with_ids(value, known):
    """The longest name first: «Acme Sales» begins with «Acme»."""
    if isinstance(value, list): return [with_ids(one, known) for one in value]
    if isinstance(value, dict): return {name: with_ids(one, known) for name, one in value.items()}
    if isinstance(value, str) and "$" in value:
        for name in sorted(known, key=len, reverse=True): value = value.replace("$" + name, known[name])
    return value


def with_names(value, known):
    if isinstance(value, (list, tuple)): return [with_names(one, known) for one in value]
    if isinstance(value, dict): return {name: with_names(one, known) for name, one in value.items()}
    if value is None or isinstance(value, (bool, int, float)): return value
    return next(("$" + name for name, id in known.items() if id == str(value)), str(value))
