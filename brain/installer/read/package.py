"""One whole Package, read from its files. package.py names the other files; each file holds words, and nothing of any of them is run."""
import ast
import re
from dataclasses import dataclass, replace

from installer import Refused
from installer.read import clean
from installer.read.classes import Word, is_text, read_class, said_in
from installer.read.folder import files_of
from installer.read.lines import imports_of, is_named_value, named_value, package_line
from installer.read.source import numbers, source_of
from installer.read.steps import filled
from installer.read.values import Call, Name, Scope, where

# which words stand in which folder, so that whoever looks for a Tool knows where. In package.py itself any may stand
FOLDERS = {"models": {"Kind", "NodeFact", "Flow", "Link"}, "tools": {"Tool", "Steps"}, "automations": {"Automation", "Mapping", "Steps"},
           "connections": {"Connection", "Mapping"}, "setup": {"Collection", "Group", "Setting", "Declaration", "Files", "Outline"}}


@dataclass(frozen=True)
class Package:
    name: str
    version: str
    uses: dict
    rules: list
    source: dict
    files_kept: dict                                       # {path: text}: enough to read it again
    words: dict                                            # {name: Word}, in the order they are written
    files: dict                                            # {path: bytes}: all in its folder

    @property
    def short(self): return self.name.lower()              # how names begin: tool:library/add_book

    @property
    def pages(self): return {path: text for path, text in self.files_kept.items() if path.startswith("pages/")}

    def of(self, *words): return [one for one in self.words.values() if one.word in words]


def head_of(files):
    """what the Package line says, and nothing else is read: so one learns first which others it stands on"""
    return package_line(parsed(files, "package.py"), "package.py")


def read(folder, used=None):
    """`folder`: a folder, or the files a Brain keeps. `used`: {name: Package}, those it stands on, and those these stand on"""
    files = files_of(folder) if isinstance(folder, str) else {path: text.encode() for path, text in folder.items()}
    used = used or {}
    line = head_of(files)
    numbers(line["version"])
    missing = [name for name in line["uses"] if name not in used]
    if missing: raise Refused("missing", "%s stands on %s, which was not installed here yet. Name its folder in the same request" % (line["name"], ", ".join(missing)))
    trees = opened(files)
    scopes = scopes_of(trees, line, used, files)
    words = words_of(trees, scopes)
    words = {name: with_steps(word, finder(line["name"], words, used)) for name, word in words.items()}
    kept = {path: files[path].decode("utf-8") for path in [*trees, *pages_in(files), *sorted(set().union(*(scope.taken for scope in scopes.values())))]}
    unclean = clean.found(kept)
    if unclean: raise Refused("unsafe", "%s; everybody who gets %s could read it" % ("; ".join(unclean[:5]), line["name"]))
    return Package(source=source_of(folder) if isinstance(folder, str) else None, files_kept=kept, words=words, files=files, **line)


# ---- The files

def parsed(files, path):
    if path not in files: raise Refused("missing", "there is no %s" % path)
    try: return ast.parse(files[path].decode("utf-8"), path)
    except (SyntaxError, ValueError) as wrong:
        raise Refused("miswritten", getattr(wrong, "msg", None) or str(wrong), "%s line %s" % (path, getattr(wrong, "lineno", "?"))) from None


def opened(files):
    """{path: tree}: package.py, and every file it names by `from .models import book`, in that order"""
    trees = {"package.py": parsed(files, "package.py")}
    for line in list(trees["package.py"].body):
        if not (isinstance(line, ast.ImportFrom) and line.level): continue
        for one in imports_of(line, "package.py", ""):
            if one.module and one.module not in FOLDERS: raise Refused("miswritten", "a Package has no folder %s, only %s" % (one.module, ", ".join(FOLDERS)), one.where)
            path = "/".join(filter(None, (one.module, one.name))) + ".py"
            if path in trees: raise Refused("miswritten", "%s is named twice" % path, one.where)
            trees[path] = parsed(files, path)
    return trees


def pages_in(files):
    """its pages that are written as HTML. No other file names them: whatever stands in pages/ is one"""
    out = sorted(path for path in files if path.startswith("pages/"))
    for path in out:
        if not re.fullmatch(r"pages/[a-z0-9][a-z0-9_-]{0,60}\.html", path): raise Refused("miswritten", "pages/ holds pages, each a file such as books.html", path)
        try: files[path].decode("utf-8")
        except UnicodeDecodeError: raise Refused("miswritten", "is no text", path) from None
    return out


def folder_of(path): return path.rpartition("/")[0]


# ---- What each name means

def scopes_of(trees, line, used, files):
    """{path: Scope}. First the names each file makes, then what it takes from the others: so files may name each other in a circle"""
    scopes, made = {}, {}
    for path, tree in trees.items():
        scope = scopes[path] = Scope(path, {}, {}, files)
        imports = [one for each in tree.body if isinstance(each, ast.ImportFrom) for one in imports_of(each, path, folder_of(path))]
        for one in imports:
            if one.module == "installer.words": add(scope.words, scope, one.here, one.name, one.where)
        for each in tree.body:
            name = each.name if isinstance(each, ast.ClassDef) else said_in(each) if is_named_value(each) else None
            if name is None: continue
            if name in made: raise Refused("miswritten", "%s is made twice, here and in %s" % (name, made[name]), where(path, each))
            made[name] = path
            add(scope.names, scope, name, Name(line["name"], name) if isinstance(each, ast.ClassDef) else named_value(each, scope), where(path, each))
    for path, tree in trees.items():
        for each in tree.body:
            for one in imports_of(each, path, folder_of(path)) if isinstance(each, ast.ImportFrom) else ():
                if one.module == "installer.words" or path == "package.py" and one.own: continue
                add(scopes[path].names, scopes[path], one.here, taken(one, scopes, line, used), one.where)
    return scopes


def add(names, scope, name, means, at):
    if name in scope.words or name in scope.names: raise Refused("miswritten", "%s has two meanings in this file" % name, at)
    names[name] = means


def taken(one, scopes, line, used):
    """what an imported name means: a class by its Name, a NAME = .. by what it stands for"""
    if one.own:
        path = one.module.replace(".", "/") + ".py"
        if path not in scopes: raise Refused("miswritten", "package.py does not name %s" % path, one.where)
        if one.name not in scopes[path].names: raise Refused("missing", "%s has no %s" % (path, one.name), one.where)
        return scopes[path].names[one.name]
    name = next((name for name in line["uses"] if name.lower() == one.module), None)
    if name is None: raise Refused("miswritten", "%s is not among what this Package uses" % one.module, one.where)
    word = used[name].words.get(one.name)
    if word is None: raise Refused("missing", "%s has no %s" % (name, one.name), one.where)
    return word.said["value"] if word.word == "Value" else Name(name, one.name)


# ---- The words

def words_of(trees, scopes):
    out = {}
    for path, tree in trees.items():
        scope, may = scopes[path], FOLDERS.get(folder_of(path))
        for each in tree.body:
            at = where(path, each)
            if isinstance(each, ast.ClassDef):
                places = frozenset(name for name in map(said_in, each.body) if name and name != "steps") if is_steps(each, scope) else frozenset()
                word = read_class(each, replace(scope, places=places))
                if may and word.word not in may: raise Refused("miswritten", "a %s does not stand in %s/" % (word.word, folder_of(path)), at)
                out[word.name] = word
            elif is_named_value(each):
                out[said_in(each)] = Word("Value", said_in(each), {"value": scope.names[said_in(each)]}, "", path, each.lineno)
            elif not (is_text(each) or isinstance(each, ast.ImportFrom) or path == "package.py" and said_in(each) == "package"):
                raise Refused("miswritten", "a Package holds imports, classes, NAME = <a value> and one line package = Package(..)", at)
    return out


def is_steps(node, scope): return len(node.bases) == 1 and scope.words.get(getattr(node.bases[0], "id", None)) == "Steps"


def finder(package, words, used):
    """a Name to the Word it means"""
    def find(name, at):
        of = words if name.package == package else used[name.package].words if name.package in used else {}
        if name.name not in of: raise Refused("missing", "%s is not there" % name.name, at)
        return of[name.name]
    return find


def with_steps(word, find):
    """the word with shared Steps written out. Steps themselves stay as they are: only where they are used are their places known"""
    if word.word == "Steps":
        if not word.text: word.refuse("Steps say in their text what they do")
        if not isinstance(word.said.get("steps"), list) or not word.said["steps"]: word.refuse("Steps hold steps = [do...]")
        wrong = [name for name, one in word.own.items()
                 if not (isinstance(one, Call) and one.word == "Param" and not one.given and set(one.named) <= {"default"})]
        if wrong: word.refuse("%s is a place to fill: Param(), Param(default=..)" % ", ".join(wrong))
    if word.word not in ("Tool", "Automation"): return word
    return replace(word, said={name: filled(value, find) if name == "steps" and value is not None else value for name, value in word.said.items()})
