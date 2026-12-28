"""Every name a release refers to is declared by somebody: a type, a connection, a tool, an account key, a link code.

The brain refuses a record's name that leads nowhere. These names stand in a body as plain words, so a misspelt one is no error there:
the page or the automation simply never finds anything. release/refs.py reads them out of a release; here each is looked for in the
packages of the request, then in those in force, then in the folders beside them.

unowned.json lists, package by package, the names known to lead nowhere, each with why. They are said each time and let through; it
only gets shorter.
"""
import json
import os

from pkg import release
from pkg.read import Refused
from pkg.release import refs

SORTS = {"kind", "connection", "tool", "account", "link"}
UNOWNED = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "unowned.json")


def refuse_undeclared(brain, made, sources):
    """made: [(name, parts)] of this request; sources: the folders. {package: [what to tell its author]}: the names of
    a package that is not in force here, and the known ones. Refused for a name nobody declares."""
    left = undeclared(made)
    if not any(left.values()):
        return {}
    coming = {json.loads(parts["release.json"])["package"] for _, parts in made}
    for body in brain.every("Installed"):
        if body["package"] not in coming and any(left.values()):
            theirs = refs.in_force(brain.read("release:" + body["release"]) or {}, body)
            left = {name: found - theirs for name, found in left.items()}
    notes, owner, unowned = {}, owners(sources, {name for name, _ in made}), known() if any(left.values()) else {}
    for name, found in left.items():
        nowhere = []
        for one in sorted(found, key=lambda one: refs.said(*one)):
            folder = owner(one)
            if folder:
                notes.setdefault(name, []).append("%s names the %s of %s, which this brain does not have: it finds nothing until then" % (name, refs.said(*one), folder))
            elif refs.said(*one) in unowned.get(name, ()):
                notes.setdefault(name, []).append("%s names the %s, which nobody declares" % (name, refs.said(*one)))
            else:
                nowhere.append(refs.said(*one))
        if nowhere:
            unread = "".join("; %s could not be read (%s), so what it declares is not known" % one for one in owner.unread)
            raise Refused("%s names %s, which neither a package nor the core declares: declare it, or take the reference out%s"
                          % (name, ", ".join(nowhere), unread))
    return notes


def undeclared(made):
    """{package: {(sort, name)}}: what each release refers to and neither the core nor a release of this request declares"""
    own = set().union(*(refs.names(parts) for _, parts in made)) | {("kind", name) for name in refs.core_kinds()}
    return {name: {one for one in refs.references(parts) if one[0] in SORTS} - own for name, parts in made}


def owners(sources, but):
    """owner((sort, name)) -> the first folder beside the request whose source declares it, or None. A folder is read only when an
    earlier one did not declare the name, and once; one that cannot be read declares nothing, and owner.unread names it with why."""
    packages, read, left = release.Packages(sources), {}, sorted(set(sources.names()) - set(but))

    def owner(one):
        found = next((folder for folder, names in read.items() if one in names), None)
        while found is None and left:
            folder = left.pop(0)
            try:
                read[folder] = refs.declared(packages.get(folder))
            except (Refused, SyntaxError, ValueError, OSError) as error:
                read[folder] = set()
                owner.unread.append((folder, str(error)[:200]))
            found = folder if one in read[folder] else None
        return found

    owner.unread = []
    return owner


def known():
    """{package folder: the names of it that are known to lead nowhere, as refs.said says them}"""
    with open(UNOWNED, encoding="utf-8") as f:
        return {folder: set(names) for folder, names in json.load(f).items()}
