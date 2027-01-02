"""Lists. One member that cannot be worked out never takes the others with it."""

from core.api.language.functions import ANYTHING, LIST, LONGEST_LIST, NEW_NAME, NOTHING, NUMBER, PATH, YES_OR_NO, Operation, is_a
from core.api.language.functions.read import at


def _null(value): return None if value is NOTHING else value


def _map(work, members, name, said):
    members = work.value(members)
    return [_null(work.value_with(name, member, said)) for member in members] if is_a(LIST, members) else NOTHING


def _filter(work, members, name, test):
    members = work.value(members)
    return [member for member in members if work.value_with(name, member, test) is True] if is_a(LIST, members) else NOTHING


def _unique(members):
    kept = {}
    for member in members: kept.setdefault(_key(member), member)
    return list(kept.values())


def _key(value):
    """One key for all that is the same by compare.same. A number stands in it as text: numbers can be chosen so that all fall into one place
    of a table, and then looking for each takes as long as looking through all."""
    if isinstance(value, bool) or value is None: return (type(value).__name__, value)
    if isinstance(value, (int, float)): return ("number", str(int(value)) if isinstance(value, int) or value.is_integer() else repr(value))
    if isinstance(value, list): return ("list", tuple(map(_key, value)))
    if isinstance(value, dict): return ("object", frozenset((name, _key(inner)) for name, inner in value.items()))
    return ("text", value)


def _flatten(members):
    flat = []
    for member in members:
        flat += member if isinstance(member, list) else [member]
        if len(flat) > LONGEST_LIST: return NOTHING
    return flat


OPERATIONS = {
    "len": Operation(lambda value: len(value) if isinstance(value, (str, list)) else NOTHING, (ANYTHING,), NUMBER),
    "list": Operation(lambda *members: list(members), (ANYTHING,), LIST, more=ANYTHING),
    "map": Operation(_map, (LIST, NEW_NAME, ANYTHING), LIST, itself=True),
    "filter": Operation(_filter, (LIST, NEW_NAME, YES_OR_NO), LIST, itself=True),
    "pluck": Operation(lambda members, path: [_null(at(path, member)) for member in members], (LIST, PATH), LIST),
    "unique": Operation(_unique, (LIST,), LIST),
    "flatten": Operation(_flatten, (LIST,), LIST),
    "compact": Operation(lambda members: [member for member in members if member is not None], (LIST,), LIST),
}
