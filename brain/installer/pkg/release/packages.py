"""The packages one release can see: itself and those it uses."""
from collections import deque

from pkg.read import BASE, Refused
from pkg.words import Found, read_package


class PrecompileSources:
    """One local validation pass only. Cache immutable file bytes, never a plan
    or any installed data. Each target still gets its own fresh compiler."""
    def __init__(self, sources):
        self.sources = sources
        self.folders = tuple(sources.names())
        self.files = {}
        self.index = Packages(self)

    def names(self):
        return self.folders

    def __call__(self, folder):
        if folder not in self.files:
            self.files[folder] = self.sources(folder)
        files = self.files[folder]
        return dict(files) if files is not None else None


KEPT = {}      # folder, or (folder, "alone") -> the last readings of it: (its files, what it took from other packages, the package as read)
READINGS = 4   # kept of one folder: as it stands, as it is in force, and the two before


def reading_of(key, files, still):
    """the kept reading of these very bytes, if what it took from other packages still holds; else None"""
    for held, taken, package in list(KEPT.get(key, ())):
        if held == files and still(taken):
            return package
    return None


def keep(key, files, taken, package):
    KEPT.setdefault(key, deque(maxlen=READINGS)).appendleft((dict(files), taken, package))
    return package


def read_alone(folder, files):
    """A package by itself: enough for its Package line and its own classes. What it takes from another package stays unread."""
    return reading_of((folder, "alone"), files, lambda taken: True) or keep((folder, "alone"), files, {}, read_package(folder, files))


class Packages:
    """The packages one compile can see, by folder name, each loaded on first use.

    An install compiles a package several times against the same others, and reading is most of a compile. So a reading is kept in this
    process and taken again while the package's files are the same bytes and every package it took a template or a seeded text from is
    the same reading. A compile changes nothing of what it reads (tests/one_reading_test.py)."""

    def __init__(self, files_of):
        self.files_of = files_of
        self.loaded = {}

    def get(self, folder):
        if folder not in self.loaded:
            files = self.files_of(folder)
            if not files:
                raise Refused("no package %s" % folder)
            self.loaded[folder] = reading_of(folder, files, self.still) or self.read(folder, files)
        return self.loaded[folder]

    def still(self, taken):
        """every package a reading took something from is the same reading here"""
        return all(self.get(used) is other for used, other in list(taken.items()))

    def read(self, folder, files):
        taken = {}

        def other(used):
            taken[used] = self.get(used)
            return taken[used]
        package = read_package(folder, files, templates=lambda used, name: other(used).templates.get(name),
                               seeded=lambda used, name: other(used).seeded_bodies.get(name))
        return keep(folder, files, taken, package)

    def find(self, package, name):
        """A class this package declares, or one it imports from another package; refused when there is none by that name"""
        found = self.seek(package, name)
        if found is None:
            raise Refused("%s: no class %s, here or imported" % (package.dir, name))
        return found

    def seek(self, package, name):
        """The same, or None when there is no class by that name. A package that cannot be read is refused, never taken for none."""
        if name in package.classes:
            return Found("type", package, name, package.classes[name])
        if name in package.shapes:
            return Found("shape", package, name, package.shapes[name])
        if name in package.vocab:
            word, spec = package.vocab[name]
            return Found(word, package, name, spec)
        for what, declared in (("flow", package.flows), ("connection", package.connections), ("mapping", package.mappings)):
            if name in declared:
                return Found(what, package, name, declared[name])
        if name in package.imports:
            folder, original = package.imports[name]
            return self.seek(self.get(folder), original)
        return None

    def base_vocabulary(self, word):
        """every class of one vocabulary word Base declares: {name: spec}"""
        return {name: spec for name, (w, spec) in self.get(BASE).vocab.items() if w == word}
