"""Works a value out: plain data, with an operation wherever it says so.

Nothing here reads the database, a file or the clock. What a value may read is put in, so the same value over the same data gives the same
answer. What cannot be worked out is NOTHING, and never a guess."""

from core.api.language.functions import NOTHING, WRITTEN_OUT, TooMuch, compare, is_a, lists, numbers, read, text, time

PARTS, DEEP = 64, 8                     # operations and arguments in one value, and operations inside each other
WORK = 1000000                          # what one value may read in all: each part of what an operation is given counts one
LETTERS = 256                           # and so many letters of a text count one more
EACH_ROUND = 10                         # what one round of map or filter costs, however little it does

OPERATIONS = {}
for some in (compare, lists, numbers, read, text, time):
    if set(some.OPERATIONS) & set(OPERATIONS): raise RuntimeError("two operations have one name")
    OPERATIONS.update(some.OPERATIONS)


def value_of(said, so_far):
    """* What was written, worked out. so_far: what it may read, beside `now` and `settings`, which only operations read."""
    reads = {name: value for name, value in so_far.items() if value is not None and name not in ("now", "settings")}
    return worked_out(said, reads, so_far.get("now"), so_far.get("settings"))


def worked_out(said, reads, now=None, settings=None):
    """The same for a value that reads one thing alone, such as what a service sent."""
    work = Work(reads, now, settings or {})
    try:
        value = work.value(said)
        work.costs(value)               # one text named ten thousand times is small here, and great once it is sent
        return value
    except (TooMuch, RecursionError):
        return NOTHING


def is_operation(said): return isinstance(said, dict) and said.keys() == {"op", "args"}


def is_too_large(operation):
    """More operations and arguments than one value may have, or more of them inside each other."""
    parts, to_do = 1, [(operation, 1)]
    while to_do:
        said, deep = to_do.pop()
        if is_operation(said):
            args = said["args"] if isinstance(said["args"], list) else []
            parts += len(args)
            if deep > DEEP or parts > PARTS: return True
            to_do += [(one, deep + 1) for one in args]
        elif isinstance(said, (dict, list)):
            to_do += [(one, deep) for one in (said.values() if isinstance(said, dict) else said)]
    return False


def paths_of(said):
    """* Every path that is read anywhere in what was written, each once."""
    found, to_do = {}, [said]
    while to_do:
        one = to_do.pop()
        if is_operation(one) and one["op"] == "get" and isinstance(one["args"], list):
            found.update((path, True) for path in one["args"] if isinstance(path, str))
        elif isinstance(one, dict): to_do += one.values()
        elif isinstance(one, list): to_do += one
    return list(found)


class Work:
    """One value being worked out: what it may read, the names that map and filter gave, and how much work is left for it."""

    def __init__(self, reads, now, settings):
        self.reads, self.now, self.settings = reads, now, settings
        self.names, self.left, self.inside = {}, WORK, False

    def value(self, said):
        """What was read is never taken for an operation again: what a person or a service sent stays data, whatever it looks like."""
        if is_operation(said): return self._outermost(said)
        if isinstance(said, dict): return self._whole(said, {name: self.value(inner) for name, inner in said.items()})
        if isinstance(said, list): return self._whole(said, [self.value(inner) for inner in said])
        return said

    def value_with(self, name, member, said):
        """The same, while `name` stands for one member of a list."""
        self._spend(EACH_ROUND)
        before = self.names
        self.names = {**before, name: member}
        try: return self.value(said)
        finally: self.names = before

    def costs(self, *values):
        """Counts all that these hold, at any depth, and stops at the end of what is left."""
        to_do = list(values)
        while to_do:
            one = to_do.pop()
            self._spend(1 + (len(one) // LETTERS if isinstance(one, str) else 0))
            if isinstance(one, (dict, list)): to_do += one.values() if isinstance(one, dict) else one

    def _spend(self, units):
        self.left -= units
        if self.left < 0: raise TooMuch()

    @staticmethod
    def _whole(said, parts):
        """Plain data with a hole in it is not what was meant."""
        return NOTHING if any(part is NOTHING for part in (parts.values() if isinstance(parts, dict) else parts)) else parts

    def _outermost(self, said):
        if self.inside: return self._operation(said)
        if is_too_large(said): return NOTHING
        self.inside = True
        try: return self._operation(said)
        finally: self.inside = False

    def _operation(self, said):
        operation = OPERATIONS.get(said["op"]) if isinstance(said["op"], str) else None
        args = said["args"]
        if operation is None or not isinstance(args, list) or not operation.fewest <= len(args) <= operation.most: return NOTHING
        kinds = [operation.kind_at(place) for place in range(len(args))]
        if not all(isinstance(arg, str) for kind, arg in zip(kinds, args, strict=True) if kind in WRITTEN_OUT): return NOTHING
        if operation.itself: value = operation.does(self, *args)
        else:
            given = [self.value(arg) for arg in args]
            if not all(map(is_a, kinds, given)): return NOTHING
            self.costs(*given)
            value = operation.does(*given)
        return value if is_a(operation.gives, value) else NOTHING
