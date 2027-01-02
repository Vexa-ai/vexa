"""When something holds: all of these, or any of these, or one operation that says yes or no."""

from core.api.language import check_value as form
from core.api.language.functions import ANYTHING, NOTHING, YES_OR_NO
from core.api.language.value import is_operation, paths_of, value_of

# A search asks this of thousands of Nodes, one after another.
IN_ONE_GROUP, GROUPS_DEEP, ARGUMENTS_IN_ALL = 16, 4, 1024
# What stands in a search for a value that could not be worked out before it. It is of any kind, so it may stand wherever a value may.
NEVER_KNOWN = {"op": "field", "args": [None, "nothing"]}
CLOCK = ("now", "now_plus", "past", "future")
# All that a search knows of what is worked out from a record: core/sql/reading/condition.sql. The others make a value, and no search asked for one.
SEARCHED = ("get", "field", "eq", "ne", "lt", "le", "gt", "ge", "in", "contains", "starts_with", "exists", "missing", "past", "future", "and", "or", "not", "now",
            "now_plus")


def holds(condition, body):
    """* True only when it is surely so. No condition: always."""
    if condition is None: return True
    group = _group_of(condition)
    if group is None: return is_operation(condition) and value_of(condition, body) is True
    kind, members = group
    return (all if kind == "all" else any)(holds(member, body) for member in members)


def search_for(condition, so_far):
    """* The same condition for a search. The database reads the record; what else it reads is worked out here and put in. What reads no record is settled here.

    True: every record will do. False: none will."""
    group = _group_of(condition)
    if group is None:
        return _put_in(condition, so_far) if _reads_record(condition) else holds(condition, so_far)
    kind, members = group
    ready = [search_for(member, so_far) for member in members]
    settles = kind == "any"                                    # one yes settles `any`, one no settles `all`
    if any(one is settles for one in ready): return settles
    left = [one for one in ready if not isinstance(one, bool)]
    return {kind: left} if left else not settles


def check_condition(condition, search=False):
    """* What is wrong with it. search: it comes from outside and goes to the database as it is, so it reads nothing but the record."""
    return form.looked_through(condition, lambda place: check_as_it_is(condition, place) if search else check(condition, place))


def check(condition, place):
    """The same with a place in its hand, for whoever has a condition inside something else."""
    if sum(len(one["args"]) for one in form.every_operation(condition) if isinstance(one["args"], list)) > ARGUMENTS_IN_ALL:
        place.say("has more than %d arguments" % ARGUMENTS_IN_ALL)
    _check_group(condition, place, 1)


def check_search(condition, place):
    """The same for one that is made ready by search_for: what reads no record is worked out before it, by any operation."""
    check(condition, place)
    _only_searched([one for one in form.every_operation(condition) if _reads_record(one)], place)


def check_as_it_is(condition, place):
    """The same for one that the database is asked as it stands."""
    check(condition, place.reading(("record",)))
    _only_searched(form.every_operation(condition), place)


def _only_searched(operations, place):
    for one in operations:
        if one["op"] not in SEARCHED: place.say("a search has no operation %s" % str(one["op"])[:40])


def reads_the_clock(said):
    """* Anywhere in what was written."""
    return any(one["op"] in CLOCK for one in form.every_operation(said))


def _put_in(said, so_far):
    """What only the database can read stays an operation. What is worked out never looks like one: a person's text would be obeyed."""
    if is_operation(said) and _reads_record(said): return {"op": said["op"], "args": [_put_in(arg, so_far) for arg in said["args"]]}
    if isinstance(said, list) and _reads_record(said): return [_put_in(one, so_far) for one in said]
    if isinstance(said, dict) and _reads_record(said): return {name: _put_in(one, so_far) for name, one in said.items()}
    value = value_of(said, so_far)
    return NEVER_KNOWN if value is NOTHING or any(True for _ in form.every_operation(value)) else value


def _reads_record(said):
    return any(path.split(".")[0] == "record" for path in paths_of(said)) or any(one["op"] == "var" for one in form.every_operation(said))


def _group_of(condition):
    """(all or any, its members), or None when it is no group."""
    if not isinstance(condition, dict) or len(condition) != 1: return None
    (kind, members), = condition.items()
    return (kind, members) if kind in ("all", "any") and isinstance(members, list) else None


def _check_group(condition, place, deep):
    group = _group_of(condition)
    if group is None:
        if not is_operation(condition): return place.say("is {all: [...]}, {any: [...]} or an operation")
        if form.value(condition, place) not in (YES_OR_NO, ANYTHING): place.say("says neither yes nor no")
        return
    kind, members = group
    if deep > GROUPS_DEEP: return place.say("has more than %d groups inside each other" % GROUPS_DEEP)
    if not 1 <= len(members) <= IN_ONE_GROUP: place.at(kind).say("holds 1 to %d conditions" % IN_ONE_GROUP)
    for number, member in enumerate(members): _check_group(member, place.at(kind).at(number), deep + 1)
