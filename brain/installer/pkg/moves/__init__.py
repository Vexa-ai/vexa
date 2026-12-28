"""The schema rule: five checks an install says the result of. Beside it the mover that turns a field into a link (moves, to_*, sent,
steps, records), which no install runs: it stays here, since the release loop's trial imports pkg.moves.records and to_field."""

from .ceilings import bodies_of, ceilings_of, every, said, signal


def seen_from(files_of, name):
    """what the checks read of a package beside its compiled records: (the package as read; {the name of a Type in its reach: its class};
    a Type's classes, base first; what a class calls a Shape or a Flow; a Type's relations)"""
    from pkg.release import Packages
    from pkg.words import type_body, type_chain
    packages = Packages(files_of)
    package = packages.get(name)
    known = {}
    for near in [package] + [packages.get(used.lower()) for used in package.line.get("uses") or {}]:
        for cls in near.classes.values():
            if not cls.meta.get("abstract"):
                known.setdefault(cls.name, cls)                                         # the package's own first
    return (package, known, lambda cls: type_chain(packages, cls), lambda layer, called: packages.find(layer.pkg, called).spec,
            lambda cls: type_body(packages, cls, cls.pkg).get("relations") or {})


def compiled(roots):
    """(name, files_of, parts) of every package in these folders"""
    from pkg.read import folders, from_disk
    from pkg.release import PrecompileSources, compile_package
    files_of = PrecompileSources(from_disk(*roots))
    for name in folders(*roots):
        yield name, files_of, compile_package(files_of, name)


def packages_folder():
    from pkg import packages_root
    return packages_root()


def of_changes(changes, roots=None):
    """the line of each package the one request installs, where the packages folder keeps ceilings; else nothing is said"""
    from pkg.read import from_disk
    roots = roots or [packages_folder()]
    files_of, ceilings = from_disk(*roots), ceilings_of(roots)
    for change in changes if ceilings is not None else ():
        name = change.package.lower()
        yield said(name, signal(files_of, name, [record["body"] for record in change.records if isinstance(record["body"], dict)], ceilings))
