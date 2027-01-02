"""Which Packages are in force for somebody, and what the installed ones declared for the whole Brain: remembered in this process, for it is asked all the time."""

import threading

from core.api.changes import listener
from core.api.request.forms import ALL, THE_WORKER
from core.api.request.remembered import Memory
from core.api.request.transaction import as_caller

HEARD_SECONDS = 5       # when the database was silent for longer, a change may have been missed

# Of each Package the version nearest to me: my own Groups first, in the order in which who_am_i names them, then «all».
NEAREST = """SELECT DISTINCT ON (p.name) p.package::text, p.name, p.version
               FROM unnest(%s::uuid[]) WITH ORDINALITY AS mine(at_group, place), core_packages_at(mine.at_group) p
              WHERE NOT p.gone ORDER BY p.name, mine.place"""


def packages_of(caller, groups):
    """* What is in force for somebody in these Groups. -> rows of package, name, version"""
    with as_caller(caller) as base: return base.execute(NEAREST, ([*groups, ALL],))


def declared():
    """* What the installed Packages said for the whole Brain: {key: value}. When it cannot be read, that is a refusal and never «nothing»."""
    return {key: value for key, (value, _) in _DECLARED.get().items()}


def declared_by():
    """* Which Package said each of them: {key: its id}."""
    return {key: package for key, (_, package) in _DECLARED.get().items()}


class _Declared:
    """{key: (value, its Package)}, dropped at a change of «all», which the name of a new Package is, or of a Package: an install writes on each one it changed, also
    when nothing but a declaration is another. When nobody hears the changes, it is read each time."""

    def __init__(self): self.kept, self.changes, self.lock, self.follows, self.nodes = Memory(60), 0, threading.Lock(), False, {ALL}

    def get(self):
        if not self.follows:
            self.follows = True
            listener.follow(self._changed)
        silent = listener.listen()["heard"]
        if silent is None or silent > HEARD_SECONDS: return self._read()
        kept = self.kept.get("declared")
        if kept is not None: return kept
        changes, value = self.changes, self._read()
        with self.lock:
            if changes == self.changes: self.kept.keep("declared", value)       # nothing changed while it was read
        return value

    def _read(self):
        with as_caller(THE_WORKER) as base:
            self.nodes = {ALL, *(package for package, in base.execute("SELECT package::text FROM core_packages_at(%s)", (ALL,)))}     # first: so no change falls between
            return {key: (value, package) for key, value, package in base.execute("SELECT key, value, package::text FROM core_declarations()")}

    def _changed(self, nodes):
        """These Nodes changed. None: it cannot be said which."""
        if nodes is None or nodes & self.nodes:
            with self.lock:
                self.changes += 1
                self.kept.forget("declared")


_DECLARED = _Declared()
