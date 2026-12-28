"""A LinkKind: one code, one meaning, in every package."""

from pkg.read import Refused
from .names import setup_key, snake
from .part import SEEN_BY_ALL, add, seed


def link_code_of(packages, package, class_name, where):
    """a LinkKind's own code (Parent -> 151), as the core stores it on each link: the Shell matches links by it, never by a name"""
    found = packages.find(package, class_name)
    if found.what != "LinkKind" or "code" not in found.spec:
        raise Refused("%s: %s is no LinkKind with a code of its own" % (where, class_name))
    return found.spec["code"]


def linked_link_of(packages, package, class_name, where):
    """a linked column's link: a LinkKind's own code, or "in" for the core's Filed link (core = ["in"]: what is filed in a space),
    which the Shell reads by link_kind=in; no other core-only LinkKind, since the Shell reads none other"""
    found = packages.find(package, class_name)
    if found.what == "LinkKind" and "code" not in found.spec and list(found.spec.get("core") or []) == ["in"]:
        return "in"
    return link_code_of(packages, package, class_name, where)


CORE_LINK_WORDS = {"member", "see", "change", "same_as", "in", "owned_by", "keeps"}


def add_link_names(package, parts):
    """Base only: the names of its coded LinkKinds (About -> about at 103), as one LinkKinds record filed in Base's Setup, so the core
    knows them (core_link_names(): LinkKind/LinkKinds records filed in a Setup landed on "all"). The door's binding reads "about"
    by name (core/api/signin/binding.py LINK); with no name declared nobody's record counts. A core link word is never a name here."""
    if "setup.json" not in parts:
        return
    names = {}
    for name, (word, spec) in sorted(package.vocab.items()):
        if word != "LinkKind" or "code" not in spec:
            continue
        called = snake(name)
        if called not in CORE_LINK_WORDS:
            names[str(spec["code"])] = called
    if names:
        add(parts, "linkkinds.json", {"kind": "LinkKinds", "names": names},
            seed("linkkinds:%s/%s" % (package.dir, package.line["version"]), 43, inside=["@seed:" + setup_key(package)], see=SEEN_BY_ALL))
