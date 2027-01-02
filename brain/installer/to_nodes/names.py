"""The name of each Node, and what the names in a Package stand for. A name says no version: the next version writes the same Node again."""
import re

from installer import Refused
from installer.read.values import Call, Name
from installer.to_nodes.check import MARK, refuse_misfit

NAMED = {"Tool": "tool", "Automation": "automation", "Mapping": "mapping", "NodeFact": "node-fact"}
BRINGS_ONE = (*NAMED, "Kind", "Connection", "Collection", "Group")       # words that become a Node of their own name
OTHERS = ("type", "link", "declaration", "contribution", "file", "outline", "automation-identity", "automations")     # Nodes no word is the name of
SETUP = "@setup"
ANY = Name("", "Kind")                                      # where the class of a Kind stands: whatever Kind it is


def snake(name): return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name).lower()


def hyphenated(name): return snake(name).replace("_", "-")


def node(name, body, inside=(), links=(), literal=False):
    """one Node as shared/contracts/package has it. `inside`: marks of where it is filed. `links`: [(link, mark)], what else it is tied to. `literal`: its body is
    taken letter by letter. Who sees it is not said: it stands in the Group where the Package is installed"""
    out = {"name": name, "body": body, **({"literal": True} if literal else {})}
    if inside or links: out["links"] = [{"kind": kind, "to": to} for kind, to in [*(("in", one) for one in inside), *links]]
    return out


class Names:
    """What a name written in this Package, or in one it uses, stands for"""

    def __init__(self, package, used): self.package, self.packages = package, {**used, package.name: package}

    @property
    def runs_as(self): return "@identity:automations:" + self.package.short

    def name_of(self, word): return Name(self.package.name, word.name)

    def word(self, name, at, *may):
        """the Word a Name means. `may`: only one of these"""
        what = " or ".join(may) or "word"
        if not isinstance(name, Name) or not name.package: raise Refused("miswritten", "here stands the name of a %s of a Package" % what, at)
        words = self.packages[name.package].words if name.package in self.packages else {}
        if name.name not in words: raise Refused("missing", "%s has no %s" % (name.package, name.name), at)
        word = words[name.name]
        if may and word.word not in may: raise Refused("miswritten", "%s is a %s, and here stands a %s" % (name.name, word.word, what), at)
        return word

    def node_name(self, name, at):
        """the name of the Node a word becomes"""
        word = self.word(name, at)
        own = "%s/%s" % (name.package.lower(), hyphenated(word.name))
        if word.word in ("Collection", "Group"):
            if word.said.get("key") is None: return "%s:%s" % (word.word.lower(), own)
            refuse_misfit("package", "node_name", word.said["key"], word)
            return word.said["key"]
        if word.word == "Kind": return "kind:" + word.name
        if word.word == "Tool": return "tool:%s/%s" % (name.package.lower(), snake(word.name))
        if word.word == "Connection": return "connection:%s" % word.said.get("name")
        if word.word not in NAMED: raise Refused("miswritten", "a %s becomes no Node of its own, so %s cannot stand here" % (word.word, name.name), at)
        return "%s:%s" % (NAMED[word.word], own)

    def mark(self, name, at):
        """how that Node is named inside another one: the core puts its id there"""
        return "@seed:" + self.node_name(name, at)

    def kind(self, said, at):
        """the name of a Kind, from its class or its text. A text is a Kind of a Package this one does not stand on, or of the core"""
        if isinstance(said, str) and re.fullmatch(r"[A-Z][A-Za-z0-9]{0,63}", said): return said
        return self.word(said, at, "Kind").name

    def kind_called(self, kind):
        """the Name of the Kind with this name, of this Package or of one it stands on; None: neither has it"""
        return next((Name(package.name, kind) for package in self.packages.values() if kind in package.words and package.words[kind].word == "Kind"), None)

    # ---- What stands in a text

    def marks_of(self, package):
        """how a text may name what this Package brings"""
        brings = {self.mark(Name(package.name, word.name), word.where) for word in package.of(*BRINGS_ONE)}
        return brings | ({"@identity:automations:" + package.short} if package.of("Automation") else set())

    def refuse_lost_marks(self):
        """`"@seed:notes:writers"`, written as a text, names a Node of this Package or of one it stands on: else the core finds nobody under it"""
        there = set().union(*map(self.marks_of, self.packages.values()))
        for word in self.package.words.values():
            if word.word in ("Value", "Outline"): continue                      # a value counts where it is used, and a line of an outline is no mark
            for mark in [mark.rstrip(".:") for said in (word.text, word.said, word.meta, word.own) for text in texts_in(said) for mark in MARK.findall(text)]:
                sort, _, name = mark.partition(":")
                if sort in ("@seed", "@identity") and mark not in there and name.partition(":")[0] not in (OTHERS if sort == "@seed" else ()):
                    raise Refused("missing", "%s: %s names nothing that this Package or one it uses brings" % (word.name, mark), word.where)


def texts_in(said):
    if isinstance(said, str): yield said
    parts = (*said, *said.values()) if isinstance(said, dict) else (*said.given, said.named) if isinstance(said, Call) else said if isinstance(said, (list, tuple)) else ()
    for one in parts: yield from texts_in(one)
