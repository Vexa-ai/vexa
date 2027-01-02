"""Yes or no: how two values compare, and what follows from it.

A database judges a search by the same rules (core/sql/reading), so a change here is a change there. Two values of different kinds have no
order: that is NOTHING and not no, so `not` around it is no yes."""

from core.api.language.functions import ANYTHING, LIST, NOTHING, TEXT, YES_OR_NO, Operation


def same(one, other):
    """Equal as JSON is equal, at any depth: 1 is 1.0, true is not 1, null is only null."""
    if _is_number(one) or _is_number(other): return _is_number(one) and _is_number(other) and one == other
    if isinstance(one, list) and isinstance(other, list): return len(one) == len(other) and all(map(same, one, other))
    if isinstance(one, dict) and isinstance(other, dict): return one.keys() == other.keys() and all(same(one[k], other[k]) for k in one)
    return type(one) is type(other) and one == other


def _is_number(value): return isinstance(value, (int, float)) and not isinstance(value, bool)


def _in_order(test):
    """Two numbers, or two texts by the numbers of their letters."""
    def compare(one, other):
        alike = _is_number(one) and _is_number(other) or isinstance(one, str) and isinstance(other, str)
        return test(one, other) if alike else NOTHING
    return Operation(compare, (ANYTHING, ANYTHING), YES_OR_NO)


def _contains(whole, part):
    if isinstance(whole, list): return any(same(member, part) for member in whole)
    return part in whole if isinstance(whole, str) and isinstance(part, str) else NOTHING


def _if(work, test, then, otherwise):
    answer = work.value(test)
    return work.value(then if answer else otherwise) if isinstance(answer, bool) else NOTHING


def _settled_by(decides):
    """`or` is settled by one yes, `and` by one no. When none settles it, one that is not known leaves it not known."""
    def ask(work, *questions):
        answers = [work.value(question) for question in questions]
        if any(answer is decides for answer in answers): return decides
        return (not decides) if all(isinstance(answer, bool) for answer in answers) else NOTHING
    return Operation(ask, (YES_OR_NO, YES_OR_NO), YES_OR_NO, more=YES_OR_NO, itself=True)


def _coalesce(work, *values):
    for said in values:
        value = work.value(said)
        if value is not NOTHING and value is not None: return value
    return NOTHING


OPERATIONS = {
    "eq": Operation(same, (ANYTHING, ANYTHING), YES_OR_NO),
    "ne": Operation(lambda one, other: not same(one, other), (ANYTHING, ANYTHING), YES_OR_NO),
    "lt": _in_order(lambda one, other: one < other),
    "le": _in_order(lambda one, other: one <= other),
    "gt": _in_order(lambda one, other: one > other),
    "ge": _in_order(lambda one, other: one >= other),
    "in": Operation(lambda value, members: any(same(value, member) for member in members), (ANYTHING, LIST), YES_OR_NO),
    "contains": Operation(_contains, (ANYTHING, ANYTHING), YES_OR_NO),
    "starts_with": Operation(lambda text, start: text.startswith(start), (TEXT, TEXT), YES_OR_NO),
    "exists": Operation(lambda work, said: work.value(said) is not NOTHING, (ANYTHING,), YES_OR_NO, itself=True),
    "missing": Operation(lambda work, said: work.value(said) is NOTHING, (ANYTHING,), YES_OR_NO, itself=True),
    "not": Operation(lambda answer: not answer, (YES_OR_NO,), YES_OR_NO),
    "and": _settled_by(False),
    "or": _settled_by(True),
    "if": Operation(_if, (YES_OR_NO, ANYTHING, ANYTHING), ANYTHING, itself=True),
    "coalesce": Operation(_coalesce, (ANYTHING,), ANYTHING, more=ANYTHING, itself=True),
}
