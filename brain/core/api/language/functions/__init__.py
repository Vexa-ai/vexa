"""What an operation is: what it takes and gives, and how large anything it handles may be. The operations themselves stand beside this file."""

from typing import Any, Callable, NamedTuple

WHOLE = 2 ** 53             # the greatest whole number, either way: past it JSON loses digits
LONGEST_TEXT = 65536        # characters of a text an operation reads or makes
LONGEST_LIST = 10000        # members of a list
MOST_ARGUMENTS = 63         # of one operation. The form in shared/contracts/language says the same


class _Nothing:
    """What is not there, or cannot be worked out. It is not None: null is there, and empty."""

    def __bool__(self): return False
    def __repr__(self): return "NOTHING"


NOTHING = _Nothing()


class TooMuch(Exception):
    """A value took more work than one value may. No operation catches it, so the whole value is NOTHING and not a part of it."""


# What an operation may take. The words stand as they are in a refusal.
NUMBER, TEXT, YES_OR_NO, LIST, TIME, ANYTHING = "a whole number", "a text", "yes or no", "a list", "a time", "anything"
# These are written out and never worked out, so all that a value reads can be seen in it.
PATH, NEW_NAME, GIVEN_NAME, SETTING = "a path", "a new name", "a name that map or filter gave", "the name of a Setting"
WRITTEN_OUT = (PATH, NEW_NAME, GIVEN_NAME, SETTING)


def is_a(kind: str, value: Any) -> bool:
    if value is NOTHING: return False
    if kind == NUMBER: return type(value) is int and abs(value) <= WHOLE
    if kind == TEXT: return isinstance(value, str) and len(value) <= LONGEST_TEXT
    if kind == YES_OR_NO: return isinstance(value, bool)
    if kind == LIST: return isinstance(value, list) and len(value) <= LONGEST_LIST
    if kind == TIME: return is_a(NUMBER, value) or is_a(TEXT, value)
    return kind == ANYTHING or isinstance(value, str)


class Operation(NamedTuple):
    does: Callable                      # gives NOTHING when it cannot
    takes: tuple                        # the kind of each argument
    gives: str
    more: str | None = None             # the kind of any further argument; None: there is none
    least: int | None = None            # how many arguments it needs, when it can do with fewer than it takes
    itself: bool = False                # `does` gets the work and its arguments as they are written, and works out only those it needs

    @property
    def fewest(self) -> int: return len(self.takes) if self.least is None else self.least

    @property
    def most(self) -> int: return MOST_ARGUMENTS if self.more else len(self.takes)

    def kind_at(self, place: int) -> str: return self.takes[place] if place < len(self.takes) else self.more
