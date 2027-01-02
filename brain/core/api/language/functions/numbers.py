"""Whole numbers. Nothing is rounded in silence: what is no whole number, or too great, is NOTHING."""

from core.api.language.functions import NOTHING, NUMBER, WHOLE, Operation


def _add(made, *others):
    """It stops as soon as it is too great, as the database does, though a later one would bring it back."""
    for number in others:
        made += number
        if abs(made) > WHOLE: return NOTHING
    return made


def _div(number, by):
    """Toward zero, as the database does it: -7 by 2 is -3."""
    if by == 0: return NOTHING
    times = abs(number) // abs(by)
    return times if (number < 0) == (by < 0) else -times


def _mod(number, by):
    return NOTHING if by == 0 else number - by * _div(number, by)


OPERATIONS = {
    "add": Operation(_add, (NUMBER, NUMBER), NUMBER, more=NUMBER),
    "sub": Operation(lambda one, other: one - other, (NUMBER, NUMBER), NUMBER),
    "div": Operation(_div, (NUMBER, NUMBER), NUMBER),
    "mod": Operation(_mod, (NUMBER, NUMBER), NUMBER),
}
