"""A word written as a class: class Book(Kind), with its text and its lines. What each word may say stands in words/, and only there."""
import ast
from dataclasses import dataclass, field

from installer import Refused, words
from installer.read.values import Reader, plain, where

# the words a class may be built on: those that are not said with brackets
CLASSES = {name: word for name, word in words.__dict__.items() if isinstance(word, type) and not name.startswith("_") and word.__init__ is object.__init__}


@dataclass(frozen=True)
class Word:
    word: str                                              # "Kind", "Tool" ..; "Value" for NAME = ..
    name: str
    said: dict                                             # {line: value} of the lines this word has: on, steps, access ..
    text: str
    file: str
    line: int
    meta: dict | None = None                               # what `class Meta` says, when it is there
    named: bool = False                                    # a Kind that is a Named
    own: dict = field(default_factory=dict)                # {name: value} of its own lines: the fields of a Kind, the inputs of a Tool

    @property
    def where(self): return "%s line %d" % (self.file, self.line)

    def refuse(self, why): raise Refused("miswritten", "%s: %s" % (self.name, why), self.where)


def word_of(node, scope):
    """the word it is built on"""
    at = where(scope.file, node)
    if len(node.bases) != 1 or not isinstance(node.bases[0], ast.Name) or node.keywords or node.decorator_list:
        raise Refused("miswritten", "%s is built on one word, named plainly" % node.name, at)
    word = scope.words.get(node.bases[0].id)
    if word not in CLASSES: raise Refused("miswritten", "%s is built on %s, which is no word for that or is not imported" % (node.name, node.bases[0].id), at)
    return word


def said_in(statement):
    """the name a line gives a value to, or None when it is no such line"""
    if isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name): return statement.targets[0].id


def is_text(statement): return isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str)


def lines_of(node, scope, may, free):
    """({name: value} of the lines the word has, the same of its own). `may`: the names of the first. `free`: there may be own ones.
    An own line with a name of Python's, or of a line of the word, ends in "_": from_ and when_ are the inputs `from` and `when` of a Tool"""
    said, own, reader = {}, {}, Reader(scope)
    for line in node.body:
        if is_text(line) or isinstance(line, ast.Pass) or isinstance(line, ast.ClassDef): continue
        at, name = where(scope.file, line), said_in(line)
        if name is None: raise Refused("miswritten", "%s holds lines of the form name = value" % node.name, at)
        out = said if name in may else own
        name = name[:-1] if name.endswith("_") and name[:-1] in may else plain(name)
        if name in out: raise Refused("miswritten", "%s says %s twice" % (node.name, name), at)
        if out is own and (not free or name.startswith("_")):
            raise Refused("miswritten", "%s may not say %s, only %s" % (node.name, name, ", ".join(sorted(may))), at)
        out[name] = reader.visit(line.value)
    return said, own


def names_in(word): return {name for name, value in word.__dict__.items() if not name.startswith("_") and not isinstance(value, type)}


def read_class(node, scope):
    word = word_of(node, scope)
    named, word = word == "Named", "Kind" if word == "Named" else word
    stub, inner = CLASSES[word], [line for line in node.body if isinstance(line, ast.ClassDef)]
    if inner and (len(inner) > 1 or inner[0].name != "Meta" or not hasattr(stub, "Meta") or inner[0].bases):
        raise Refused("miswritten", "%s holds no class but one Meta" % node.name, where(scope.file, inner[-1]))
    said, own = lines_of(node, scope, names_in(stub), hasattr(stub, "_free"))
    return Word(word=word, name=node.name, named=named, file=scope.file, line=node.lineno, said=said, own=own,
                text=" ".join((ast.get_docstring(node) or "").split()), meta=lines_of(inner[0], scope, names_in(stub.Meta), False)[0] if inner else {})
