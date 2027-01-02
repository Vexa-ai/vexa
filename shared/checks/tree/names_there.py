#!/usr/bin/env python3
"""Every name our code takes is there. It looks at the whole tree at once, so a name that left is missed where nobody touched a line.

  undefined  a name in a file of Python that nothing makes, or a file that does not parse: ruff's F821 and E9, at the version below
  gone       a module of ours that is not there, or a name taken from one that does not give it: by an import, as module.name, or by a program that loads
             a file by its path

It reads Python in the files that end in .py, in programs with no ending, and in what a shell script hands to python3. In the files that only name our
code (a Dockerfile, a Makefile, the settings of supervisord, a workflow) it reads what stands after `-m`, and every `package.module:name`.

How it is run, and what --since does: sources.py.
What it cannot see: a name made while the program runs, an attribute of an object, and what a shell script calls."""
import ast
import collections
import json
import os
import re
import subprocess
import sys
import tempfile
import warnings

from sources import files, tell

RUFF = ["uvx", "ruff@0.14.9", "check", "--isolated", "--no-cache", "--exit-zero", "--quiet", "--target-version", "py312", "--select", "E9,F821", "--output-format", "json"]
RUFF_S = 300      # seconds; the whole tree takes ruff one
SPEAKS_PYTHON = re.compile(r"#!.*\bpython")
HANDED = re.compile(r"\bpython3?\b[^\n]*<<-?\s*(['\"]?)(\w+)\1[^\n]*\n(.*?)\n\s*\2\b", re.S)
NAMES_CODE = re.compile(r"(^|/)(Dockerfile[^/]*|Makefile)$|\.(conf|ya?ml|sh|mk|tpl|toml)$")
STARTED = re.compile(r"(?<![\w-])-m[\s\"',]+([a-z_]\w*(?:\.\w+)*)(?::(\w+))?|(?<![\w./:-])([a-z_]\w*(?:\.\w+)+):([A-Za-z_]\w*)\b(?!\s*:)")
LOADERS = ("spec_from_file_location", "SourceFileLoader", "spec_from_loader")
DEEP = 8      # variables followed one after another; more is a circle


def python_in(texts):
    """-> {(file, lines before it): code}"""
    out = {}
    for name, text in texts.items():
        if name.endswith(".py") or "." not in os.path.basename(name) and SPEAKS_PYTHON.match(text): out[name, 0] = text
        elif name.endswith(".sh") or text.startswith("#!"):
            for m in HANDED.finditer(text): out[name, text.count("\n", 0, m.start(3))] = m[3]
    return out


def undefined(code):
    """-> (file and line, what is wrong) of each name that nothing makes"""
    with tempfile.TemporaryDirectory() as work:
        places = list(code)
        for n, where in enumerate(places):
            with open(os.path.join(work, "%d.py" % n), "w", encoding="utf-8") as f: f.write(code[where])
        asked = subprocess.run([*RUFF, work], capture_output=True, text=True, timeout=RUFF_S)
    if asked.returncode:
        print("ruff did not run: %s" % asked.stderr.strip()[-300:])
        sys.exit(2)
    for fault in json.loads(asked.stdout):
        name, before = places[int(os.path.basename(fault["filename"])[:-len(".py")])]
        yield "%s:%d" % (name, before + fault["location"]["row"]), fault["message"]


class Ours:
    """the packages of this tree: where a module of them is, and what it gives"""

    def __init__(self, texts):
        self.texts, self.folders, self.known = texts, set(), {}
        for name in texts:
            while name: self.folders.add(name := os.path.dirname(name))
        at = collections.defaultdict(set)
        for name in texts:
            folder, last = os.path.split(name)
            if last == "__init__.py" and os.path.dirname(folder) + "/__init__.py" not in texts: at[os.path.basename(folder)].add(os.path.dirname(folder))
            elif last.endswith(".py") and folder + "/__init__.py" not in texts: at[last[:-3]].add(folder)
        # a name that stands for two things, as `tests` does, says nothing by itself
        self.roots = {package: folders.pop() for package, folders in at.items() if len(folders) == 1 and package not in sys.stdlib_module_names}

    def find(self, module):
        """-> the module's file, its folder when it has no __init__, None when it is not ours, "" when it is ours and not there"""
        top = module.split(".")[0]
        if top not in self.roots: return None
        path = os.path.join(self.roots[top], module.replace(".", "/"))
        return next((p for p in (path + ".py", path + "/__init__.py", path) if p in self.texts or p in self.folders), "")

    def module_of(self, name):
        """-> the package a file's relative imports start from, as a list, or None"""
        for top, root in self.roots.items():
            inside = os.path.join(root, top) + "/"
            if name.startswith(inside): return [top, *name[len(inside):].split("/")[:-1]]
        return None

    def gives(self, path):
        """-> the names a module has at its top; {"*"} beside them when it may have any"""
        if path in self.folders: return set()
        if path not in self.known:
            self.known[path] = found = set()
            try: todo = list(ast.parse(self.texts[path]).body)
            except SyntaxError: return {"*"}
            while todo:
                node = todo.pop()
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    found.add("*" if node.name == "__getattr__" else node.name)
                    found.update(n for inner in ast.walk(node) if isinstance(inner, ast.Global) for n in inner.names)
                    continue
                if isinstance(node, (ast.Import, ast.ImportFrom)): found.update((a.asname or a.name).split(".")[0] for a in node.names)
                if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store): found.add(node.id)
                if isinstance(node, ast.ExceptHandler) and node.name: found.add(node.name)
                todo.extend(ast.iter_child_nodes(node))
        return self.known[path]

    def lacks(self, path, name): return not name.startswith("__") and not {name, "*"} & self.gives(path)


def taken(ours, name, text):
    """-> (line, what is wrong) of each name one piece of Python takes from our packages and that is not there"""
    try: tree = ast.parse(text)
    except SyntaxError: return      # ruff has said it
    nodes, modules = list(ast.walk(tree)), {}
    for node in nodes:
        if isinstance(node, ast.Import):
            for a in node.names:
                path = ours.find(a.name)
                if path == "": yield node.lineno, "%s is not there" % a.name
                elif path and a.asname: modules[a.asname] = (a.name, path)
        if not isinstance(node, ast.ImportFrom): continue
        here = ours.module_of(name) if node.level else []
        if here is None: continue
        module = ".".join([*here[:len(here) - node.level + 1], *filter(None, [node.module])] if node.level else [node.module])
        path = ours.find(module)
        if path == "": yield node.lineno, "%s is not there" % module
        for a in node.names if path else []:
            below = ours.find("%s.%s" % (module, a.name))
            if below: modules[a.asname or a.name] = ("%s.%s" % (module, a.name), below)
            elif a.name != "*" and ours.lacks(path, a.name): yield node.lineno, "%s does not give %s" % (module, a.name)
    again = {n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)} | {n.arg for n in nodes if isinstance(n, ast.arg)}
    within = [(nodes, name, *of) for name, of in modules.items() if name not in again] + list(loaded(ours, tree, nodes))
    for where, name, module, path in within:
        for node in where:
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and isinstance(node.value, ast.Name) and node.value.id == name:
                if not ours.find("%s.%s" % (module, node.attr)) and ours.lacks(path, node.attr): yield node.lineno, "%s does not give %s" % (module, node.attr)


def loaded(ours, tree, nodes):
    """-> (the nodes of the function, its variable, the file, the file) where a program loads a file of ours by its path. In an image that path begins
    otherwise than here, so the longest end of it that is a file of ours counts"""
    functions = [n for n in nodes if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    for node in nodes:
        if not isinstance(node, ast.Assign) or not isinstance(node.targets[0], ast.Name) or called(node.value) != "module_from_spec": continue
        around = [f for f in functions if f.lineno <= node.lineno <= f.end_lineno]
        scope = list(ast.walk(max(around, key=lambda f: f.lineno) if around else tree))
        path = "/".join(words_of(node.value, {t.id: n.value for n in [*tree.body, *scope] if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}))
        parts = [part for part in path.split("/") if part]
        for n in range(len(parts) - 1):
            ends = [f for f in ours.texts if ("/" + f).endswith("/" + "/".join(parts[n:]))]
            if len(ends) == 1: yield scope, node.targets[0].id, ends[0], ends[0]
            if ends: break


def called(node): return getattr(node.func, "attr", getattr(node.func, "id", "")) if isinstance(node, ast.Call) else ""


def words_of(node, made, deep=0):
    """-> the texts an expression is put together from, its variables followed to where they are made; the name a loader gives a module is not one"""
    if isinstance(node, ast.Name): return words_of(made[node.id], made, deep + 1) if node.id in made and deep < DEEP else []
    if isinstance(node, ast.Constant): return [node.value] if isinstance(node.value, str) else []
    parts = list(ast.iter_child_nodes(node))
    if called(node) in LOADERS: parts = node.args[1:]
    return [word for part in parts for word in words_of(part, made, deep)]


def started(ours, text):
    """-> (line, what is wrong) of each module of ours that a file which is no Python names"""
    for m in STARTED.finditer(text):
        module, name = m[1] or m[3], m[2] or m[4]
        path, line = ours.find(module), text.count("\n", 0, m.start()) + 1
        if path == "": yield line, "%s is not there" % module
        elif path and name and ours.lacks(path, name): yield line, "%s does not give %s" % (module, name)


def faults(root):
    texts = files(root, ("",), tests=True)
    warnings.simplefilter("ignore", SyntaxWarning)      # ruff reads the same files and has the say
    code, ours = python_in(texts), Ours(texts)
    for where, wrong in undefined(code): yield where, wrong, wrong
    for (name, before), text in code.items():
        for line, wrong in taken(ours, name, text): yield "%s:%d" % (name, before + line), wrong, wrong
    for name, text in texts.items():
        if NAMES_CODE.search(name) or (name, 0) not in code and text.startswith("#!"):
            for line, wrong in started(ours, text): yield "%s:%d" % (name, line), wrong, wrong


if __name__ == "__main__": tell(faults, "every name our code takes is there")
