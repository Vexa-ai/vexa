"""What may stand to the right of "=" in a Package. It is read from the text and nothing of it is run, so a value is one of these and nothing else:

    plain data    a text, a number, True, None, [..], {..}
    Name          a word of this Package, of another, or of the language: Author, Author.books, TheGroup
    Path          what stands there when the work is done: record.state, arg.title
    Call          a word with brackets: Field(max=80), do.make(..). An operation too: a == b is Call("eq", [a, b])
    Filled        a place to fill, in shared Steps
"""
import ast
import keyword
import math
from dataclasses import dataclass, field

from installer import Refused
from installer.words import WORDS

PATHS = {"record", "prev", "fact", "trigger", "each", "answer", "steps", "target", "failure", "rev", "arg", "node", "caller", "it"}
FAMILY = "do"                                              # do.make(..): the word is both names together
OPERATIONS = {ast.Add: "add", ast.Sub: "sub", ast.FloorDiv: "div", ast.Mod: "mod", ast.And: "and", ast.Or: "or",
              ast.Eq: "eq", ast.NotEq: "ne", ast.Lt: "lt", ast.LtE: "le", ast.Gt: "gt", ast.GtE: "ge", ast.In: "in"}


@dataclass(frozen=True)
class Name:
    package: str                                           # "" for a word of the language
    name: str
    member: str | None = None


@dataclass(frozen=True)
class Path:
    parts: tuple


@dataclass(frozen=True)
class Filled:
    name: str


@dataclass
class Call:
    word: str
    given: list = field(default_factory=list)
    named: dict = field(default_factory=dict)
    where: str = field(default="", compare=False)


@dataclass
class Scope:
    """what the names in one file mean"""
    file: str
    words: dict                                            # name here: word of the language
    names: dict                                            # name here: a Name, or what a NAME = .. stands for
    texts: dict                                            # path: bytes, for text_file
    taken: set = field(default_factory=set)                # the paths text_file took
    places: frozenset = frozenset()                        # the places to fill, inside Steps


def where(file, node): return "%s line %d" % (file, getattr(node, "lineno", 0))


def plain(name):
    """as_ is written for as, because as is a word of Python"""
    return name[:-1] if name.endswith("_") and (keyword.iskeyword(name[:-1]) or name in WORDS) else name


def whole(value): return isinstance(value, int) and not isinstance(value, bool)


def joined(parts):
    """a text put together. At once when all of it is known"""
    if all(isinstance(p, str) or whole(p) for p in parts): return "".join(map(str, parts))
    return Call("concat", parts)


class Reader(ast.NodeVisitor):
    """One value of one file. Every form it does not name is refused, so whatever Python learns to write, a Package cannot"""

    def __init__(self, scope): self.scope = scope

    def refuse(self, node, why): raise Refused("miswritten", why, where(self.scope.file, node))

    def generic_visit(self, node): self.refuse(node, "%s may not stand in a Package" % ast.unparse(node)[:80])

    # ---- plain data

    def visit_Constant(self, node):
        value = node.value
        if not (value is None or isinstance(value, (str, bool, int)) or isinstance(value, float) and math.isfinite(value)): self.generic_visit(node)
        return value

    def visit_List(self, node): return [self.visit(one) for one in node.elts]

    visit_Tuple = visit_List

    def visit_Dict(self, node):
        out = {}
        for key, value in zip(node.keys, node.values):
            name = self.visit(key) if key else None
            if not isinstance(name, str): self.refuse(value, "the name of a field is a text")
            if name in out: self.refuse(value, "%s is said twice" % name)
            out[name] = self.visit(value)
        return out

    def visit_JoinedStr(self, node):
        parts = []
        for one in node.values:
            if isinstance(one, ast.FormattedValue):
                if one.conversion != -1 or one.format_spec: self.refuse(node, "in f\"..\" a value stands alone in its {}")
                one = one.value
            parts.append(self.visit(one))
        return joined(parts)

    # ---- names

    def visit_Name(self, node):
        name = node.id
        if name in self.scope.places: return Filled(plain(name))
        if name in self.scope.names: return self.scope.names[name]
        word = self.scope.words.get(name)
        if word in PATHS: return Path((word,))
        if word: return Name("", word)
        self.refuse(node, "%s is neither written here nor imported" % name)

    def visit_Attribute(self, node):
        of, name = self.visit(node.value), plain(node.attr)
        if isinstance(of, Path) and of.parts == ("arg",): name = name.removesuffix("_")      # arg.when_ is the input that stands as when_ = Field(..)
        if isinstance(of, Path): return Path(of.parts + (name,))
        if isinstance(of, Name) and of.package and of.member is None: return Name(of.package, of.name, name)
        self.generic_visit(node)

    # ---- a word with brackets

    def visit_Call(self, node):
        word = self.called(node.func)
        if any(k.arg is None for k in node.keywords): self.refuse(node, "** does not stand in a Package")
        given, named = [self.visit(one) for one in node.args], {}
        for one in node.keywords:
            if plain(one.arg) in named: self.refuse(node, "%s is said twice" % one.arg)
            named[plain(one.arg)] = self.visit(one.value)
        if isinstance(word, Call): return self.key(node, word, given, named)
        if word == "text_file": return self.text_file(node, given, named)
        return Call(word, given, named, where(self.scope.file, node))

    def called(self, node):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and self.scope.words.get(node.value.id) == FAMILY:
            return "%s.%s" % (FAMILY, plain(node.attr))
        if isinstance(node, ast.Name):
            if node.id in self.scope.words: return plain(self.scope.words[node.id])
            known = self.scope.names.get(node.id)
            if isinstance(known, Call) and known.word == "Key": return known
        self.refuse(node, "%s is no word that takes brackets" % ast.unparse(node)[:80])

    def key(self, node, key, given, named):
        """CHARGE(answer.id), with CHARGE = Key("group:billing/ledger", "charge")"""
        if len(given) != 1 or set(named) - {"via", "by"}: self.refuse(node, "a Key takes one value, and via and by")
        if set(named) & set(key.named): self.refuse(node, "the Key itself says %s already" % ", ".join(sorted(set(named) & set(key.named))))
        group, prefix = key.given
        return {"key": given[0], "within": group if group == "my_group" else "@seed:" + group, "prefix": prefix, **key.named, **named}

    def text_file(self, node, given, named):
        path = given[0] if len(given) == 1 and not named else None
        if not isinstance(path, str) or path not in self.scope.texts: self.refuse(node, "text_file names a file of this folder")
        self.scope.taken.add(path)
        try: return self.scope.texts[path].decode("utf-8").strip()
        except UnicodeDecodeError: self.refuse(node, "%s is no text" % path)

    # ---- an operation, as Python writes it

    def visit_BinOp(self, node):
        name, a, b = OPERATIONS.get(type(node.op)), self.visit(node.left), self.visit(node.right)
        if isinstance(node.op, ast.Mult) and whole(a) and whole(b): return a * b                 # 90 * 86400. The Brain itself does not multiply
        if name is None: self.generic_visit(node)
        if whole(a) and whole(b) and name in ("add", "sub"): return a + b if name == "add" else a - b
        if name == "add" and isinstance(a, str) and isinstance(b, str): return a + b
        return Call(name, [a, b], where=where(self.scope.file, node))

    def visit_BoolOp(self, node):
        return Call(OPERATIONS[type(node.op)], [self.visit(one) for one in node.values], where=where(self.scope.file, node))

    def visit_UnaryOp(self, node):
        value = self.visit(node.operand)
        if isinstance(node.op, ast.Not): return Call("not", [value], where=where(self.scope.file, node))
        if isinstance(node.op, ast.USub) and isinstance(value, (int, float)) and not isinstance(value, bool): return -value
        if isinstance(node.op, ast.USub) and isinstance(value, Call): return Call("sub", [0, value], where=where(self.scope.file, node))
        self.generic_visit(node)

    def visit_Compare(self, node):
        if len(node.ops) != 1: self.refuse(node, "one comparison at a time, joined by `and`")
        op, a, b = node.ops[0], self.visit(node.left), self.visit(node.comparators[0])
        at = where(self.scope.file, node)
        if isinstance(op, ast.NotIn): return Call("not", [Call("in", [a, b], where=at)], where=at)
        if type(op) not in OPERATIONS: self.refuse(node, "whether something is there is asked by exists(..) and missing(..)")
        return Call(OPERATIONS[type(op)], [a, b], where=at)

    def visit_IfExp(self, node):
        return Call("if", [self.visit(node.test), self.visit(node.body), self.visit(node.orelse)], where=where(self.scope.file, node))
