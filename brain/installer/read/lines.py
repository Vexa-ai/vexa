"""The lines of a file that are no class: the Package line, what is imported, and NAME = a value, such as NAME = [..] or NAME = Key(..)."""
import re
from dataclasses import dataclass

from installer import Refused
from installer.words import WORDS
from installer.read.classes import said_in
from installer.read.values import Call, Reader, Scope, where

NAMED = re.compile(r"[A-Z][A-Z0-9_]*")
MODULE = re.compile(r"[a-z][a-z0-9_]{0,40}")


@dataclass(frozen=True)
class Import:
    """one name of one import"""
    module: str                                            # "installer.words", "people", "models.book"
    name: str
    here: str                                              # how this file calls it
    own: bool                                              # a file of this Package
    where: str


def imports_of(statement, file, inside):
    """`inside`: the folder the file stands in, "models" for models/book.py"""
    at, level, module = where(file, statement), statement.level, statement.module or ""
    if level > (2 if inside else 1): raise Refused("miswritten", "an import leads out of the folder", at)
    if level == 1 and inside: module = ".".join(filter(None, (inside, module)))
    if level == 0 and module != "installer.words" and not MODULE.fullmatch(module):
        raise Refused("miswritten", "only words, another Package or a file of its own are imported", at)
    out = []
    for one in statement.names:
        if one.name == "*": raise Refused("miswritten", "each name that is used is imported by itself, never *", at)
        if level and one.asname: raise Refused("miswritten", "%s is a name of this Package, so it keeps it" % one.name, at)
        if module == "installer.words" and one.name not in WORDS: raise Refused("miswritten", "there is no word %s" % one.name, at)
        out.append(Import(module, one.name, one.asname or one.name, bool(level), at))
    return out


def is_named_value(statement): return NAMED.fullmatch(said_in(statement) or "") is not None


def named_value(statement, scope):
    """what a NAME in capitals stands for: any value, so that it is written once. It may use the words and the names above it"""
    name, at, value = said_in(statement), where(scope.file, statement), Reader(scope).visit(statement.value)
    if isinstance(value, Call) and value.word == "Key":
        if len(value.given) != 2 or set(value.named) - {"via", "by"} or not all(isinstance(one, str) and one for one in value.given):
            raise Refused("miswritten", '%s = Key("<name of a Group>", "<prefix>"), with via and by if wanted' % name, at)
    if value in (None, "", [], {}): raise Refused("miswritten", "%s stands for nothing" % name, at)
    return value


def package_line(tree, file):
    """what `package = Package(..)` says: {name, version, uses, rules}"""
    lines = [one for one in tree.body if said_in(one) == "package"]
    if len(lines) != 1: raise Refused("miswritten", "one line says package = Package(..)", file)
    at = where(file, lines[0])
    said = Reader(Scope(file, {"Package": "Package"}, {}, {})).visit(lines[0].value)
    if not isinstance(said, Call) or len(said.given) != 2 or set(said.named) - {"uses", "rules"}:
        raise Refused("miswritten", 'package = Package("<name>", "<version>", uses={..}, rules=[..])', at)
    out = {"name": said.given[0], "version": said.given[1], "uses": {}, "rules": [], **said.named}
    texts = lambda values: all(isinstance(one, str) and one.strip() for one in values)
    if not texts([out["name"], out["version"]]) or not re.fullmatch(r"[A-Z][A-Za-z0-9]{0,39}", out["name"]):
        raise Refused("miswritten", "the name of a Package is one word with a capital", at)
    if not isinstance(out["uses"], dict) or not texts([*out["uses"], *out["uses"].values()]):
        raise Refused("miswritten", 'uses = {"<Package>": "^1.0"}', at)
    if not isinstance(out["rules"], list) or not texts(out["rules"]): raise Refused("miswritten", "rules is a list of sentences", at)
    return out
