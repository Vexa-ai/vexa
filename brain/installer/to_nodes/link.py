"""The name of a link, and what a Relation or a Reverse says of its ends."""
from dataclasses import dataclass

from installer import Refused
from installer.read.values import Call, Name
from installer.to_nodes.check import refuse_misfit
from installer.to_nodes.names import ANY, SETUP, node, snake

OF_THE_BRAIN = ("in", "owned_by", "shown_in")              # links of the core that a Package may give a name of its own


@dataclass(frozen=True)
class Ends:
    links: tuple                                           # names. More than one: a Link made of the core's own
    way: str | None = None                                 # "out": it begins here, "in": it ends here
    kind: str | None = None                                # the Kind at the other end. None: whatever it is


def names_of(word):
    """by which names the core knows this link"""
    code, core = word.said.get("code"), word.said.get("core")
    if (code is None) == (core is None): word.refuse("a Link says code, a number from 100 to 999, or core, which links of the Brain it is made of")
    if core is None:
        refuse_misfit("package", "link_kind", {"code": code, "name": snake(word.name)}, word)
        return (snake(word.name),)
    if not isinstance(core, list) or not core or not set(core) <= set(OF_THE_BRAIN): word.refuse("core is a list of %s" % " and ".join(OF_THE_BRAIN))
    return tuple(core)


def link_nodes(names):
    """what the core is told: which code has which name"""
    out = []
    for word in names.package.of("Link"):
        if "code" in word.said:
            body = {"kind": "LinkKind", "code": word.said["code"], "name": names_of(word)[0], **({"about": word.text} if word.text else {})}
            out.append(node("link:%s/%s" % (names.package.short, names_of(word)[0]), body, inside=[SETUP]))
        else: names_of(word)
    return out


def ends_of(said, names, at):
    """About, Book.author, Author.books, or a link by its name as a text"""
    if isinstance(said, str): return Ends((said,))
    if isinstance(said, Name) and said.member is None: return Ends(names_of(names.word(said, at, "Link")))
    relation = names.word(said, at, "Kind").own.get(said.member) if isinstance(said, Name) and said.package else None
    if not is_relation(relation): raise Refused("miswritten", "here stands a Link, or a Relation of a Kind, such as Book.author", at)
    return relation_ends(relation, names)


def is_relation(said): return isinstance(said, Call) and said.word in ("Relation", "Reverse")


def relation_ends(said, names):
    """Relation(Author, via=WrittenBy) begins at the Kind it stands in, and Relation(Kind, via=About) leads to a Node of any. Reverse(Book.authors) is
    that same link, seen from Author"""
    if said.word == "Relation":
        if len(said.given) != 1 or set(said.named) != {"via"}: raise Refused("miswritten", "Relation(<a Kind>, via=<a Link>)", said.where)
        return Ends(names_of(names.word(said.named["via"], said.where, "Link")), "out", None if said.given[0] == ANY else names.kind(said.given[0], said.where))
    of = said.given[0] if len(said.given) == 1 and not said.named else None
    direct = names.word(of, said.where, "Kind").own.get(of.member) if isinstance(of, Name) and of.member else None
    if not isinstance(direct, Call) or direct.word != "Relation": raise Refused("miswritten", "Reverse(<a Relation of a Kind>), such as Reverse(Book.authors)", said.where)
    return Ends(relation_ends(direct, names).links, "in", names.kind(Name(of.package, of.name), said.where))
