#!/usr/bin/env python3
"""Who leans on whom in Python, where it should not.

  loop       files that import each other in a circle when they are loaded
  private    a name with _ before it is taken from a file of another folder
  uses       a Package (a folder with a package.py) takes from another one that its package.py does not name under uses
  deep       or takes it from a folder inside that one, and not at its door: from shell import …
  network    a test asks an address outside: it fails when somebody else's service does, and says nothing of our code

How it is run, and what --since does: sources.py. TypeScript has gate:graph and gate:isolation for the same.
What it cannot see: a part that knows of another by its words alone, or by its tables. For that somebody reads."""
import ast
import os
import re

from sources import files, tell

ASKS = re.compile(r"\b(?:urlopen|(?:httpx|requests|client|session|aiohttp)\.(?:get|post|put|request|stream))\(\s*[fbr]?[\"']https?://(?!localhost|127\.|\[::1\]|[\w.-]*(?:test|example|invalid|local|internal)\b)[\w-]+\.[\w.-]+")


def when_loaded(tree):
    """the imports that run when the file is loaded, and not those a function makes, or those that are for types alone"""
    left = [tree]
    while left:
        n = left.pop()
        if isinstance(n, (ast.Import, ast.ImportFrom)): yield n
        elif not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) and not (isinstance(n, ast.If) and "TYPE_CHECKING" in ast.unparse(n.test)): left += ast.iter_child_nodes(n)


def circles(leans):
    """Tarjan: the sets of files that reach each other"""
    number, low, stack, out = {}, {}, [], []

    def go(at):
        number[at] = low[at] = len(number)
        stack.append(at)
        for to in leans.get(at, ()):
            if to not in number: go(to)
            if to in stack: low[at] = min(low[at], low[to])
        if low[at] == number[at]:
            one = stack[stack.index(at):]
            del stack[stack.index(at):]
            if len(one) > 1: out.append(sorted(one))
    for at in leans:
        if at not in number: go(at)
    return out


def faults(root):
    its = files(root, (".py",), tests=True)
    live, trees, leans = set(files(root, (".py",))), {}, {}
    for name, text in its.items():
        try: trees[name] = ast.parse(text)
        except SyntaxError: continue                                                       # said by changed-files.mjs: it does not parse
    tops = sorted({"", *(os.path.dirname(name.split("/__init__.py")[0]) for name in its if name.endswith("/__init__.py")), *(f for f in ("brain",) if os.path.isdir(os.path.join(root, f)))}, key=len, reverse=True)
    tops = [t + "/" if t else "" for t in tops]
    packages = {os.path.dirname(name): named(tree) for name, tree in trees.items() if os.path.basename(name) == "package.py" and "/" not in os.path.dirname(name)}

    def found(name, module):
        """the file a module is, seen from this one: first beside it, then from each folder above it"""
        path = module.replace(".", "/")
        for top in [os.path.dirname(name) + "/", *(t for t in tops if name.startswith(t) or not t)]:
            for file in (top + path + ".py", top + path + "/__init__.py"):
                if file in its: return file

    for name, tree in trees.items():
        folder = os.path.dirname(name)
        for n in when_loaded(tree):
            base = "" if isinstance(n, ast.Import) else n.module or ""
            if getattr(n, "level", 0): base = "/".join([*folder.split("/")[:len(folder.split("/")) - n.level + 1], *filter(None, base.split("."))]).replace("/", ".")
            for a in n.names:
                to = found(name, (base + "." if base else "") + a.name) or found(name, base) if not isinstance(n, ast.Import) else found(name, a.name)
                if not to or to == name: continue
                if name in live and to in live: leans.setdefault(name, set()).add(to)
                if name in live and isinstance(n, ast.ImportFrom) and a.name.startswith("_") and not a.name.startswith("__") and os.path.dirname(to) != folder:
                    yield "%s:%d" % (name, n.lineno), "takes %s of %s, which is private there" % (a.name, to), (os.path.basename(name), a.name)
        mine = name.split("/")[0]
        if name in live and mine in packages:
            for n in ast.walk(tree):
                taken = [n.module or ""] if isinstance(n, ast.ImportFrom) and not n.level else [a.name for a in n.names] if isinstance(n, ast.Import) else []
                for other, *deep in {tuple(m.split(".")) for m in taken}:
                    if other not in packages or other == mine: continue
                    if packages[other][0] not in packages[mine][1]: yield "%s:%d" % (name, n.lineno), "takes from %s, and %s/package.py does not name it under uses" % (other, mine), (name, other)
                    elif deep: yield "%s:%d" % (name, n.lineno), "takes %s.%s, and not what %s gives at its door" % (other, ".".join(deep), other), (name, other, "deep")
        if name not in live:
            for m in ASKS.finditer(its[name]): yield "%s:%d" % (name, its[name].count("\n", 0, m.start()) + 1), "asks outside in a test: %s" % m[0][-60:], (os.path.basename(name), m[0])
    for circle in circles({name: to for name, to in leans.items() if not name.endswith("__init__.py")}): yield circle[0] + ":1", "these import each other in a circle: %s" % ", ".join(circle), tuple(map(os.path.basename, circle))


def named(tree):
    """-> (the name of a Package, those it uses)"""
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "Package" and n.args:
            uses = next((k.value for k in n.keywords if k.arg == "uses"), None)
            return ast.literal_eval(n.args[0]), set(ast.literal_eval(uses)) if uses else set()
    return "", set()


if __name__ == "__main__": tell(faults, "nobody leans on what is not theirs to lean on")
