#!/usr/bin/env python3
"""What nobody uses, and what is written about but is not there. It looks at the whole tree at once.

  unused    a function or a class whose name stands nowhere but where it is made. What a decorator hands on, and what Python or a framework calls by itself, is used
  column    a column of a table that no other line names
  gone      a README names a file of its own folder that is not there
  unnamed   a file that no README names, neither that of its folder nor one above it

How it is run, and what --since does: sources.py.
What it cannot see: what only a test uses, what nobody presses, and two things of one name of which one is used. For that somebody reads."""
import ast
import collections
import fnmatch
import os
import re

from sources import files, line_of, parted, tell

MADE = re.compile(r"^(?:export[ \t]+)?(?:async[ \t]+)?(?:class|function)[ \t]+(\w+)", re.M)
CALLED_BY_ITSELF = re.compile(r"^(?:__\w+__|main|visit_\w+|do_[A-Z]+|log_message|handle|handle_\w+|setup|upgrade|downgrade|lifespan|default|GET|POST|PUT|PATCH|DELETE|[a-z_]*middleware|Page|Layout|RootLayout|NotFound|Error|Loading|metadata)$")
TABLE = re.compile(r"\bCREATE TABLE (?:IF NOT EXISTS )?(\w+) \((.*?)\n\)", re.S)
COLUMN = {".sql": re.compile(r"^  (\w+)\s+(?:uuid|text|bigint|bigserial|int|integer|smallint|boolean|jsonb?|timestamptz|date|bytea|xid8|numeric)\b", re.M), ".py": re.compile(r"^    (\w+)[ \t]*(?::[^=\n]+)?=[ \t]*(?:mapped_column|Column)\(", re.M)}
NAMED = re.compile(r"^\|[ \t]*((?:\[?`[\w./-]+\.\w+`(?:\]\([^)]*\))?(?:,[ \t]*| and )?)+)[ \t]*\|", re.M)
A_FILE = re.compile(r"\.(?:py|tsx?|m?js|cjs|sql|sh|md|json|css|html|ya?ml|toml|go)$")
WORD = re.compile(r"\w+")


def made_in(name, text):
    """-> (line, name) of each function and class at the top of a file that no decorator hands on"""
    if name.endswith(".py"):
        try: return [(n.lineno, n.name) for n in ast.parse(text).body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not n.decorator_list]
        except SyntaxError: return []
    if name.endswith((".sql", ".sh", "page.tsx", "layout.tsx")): return []
    return [(line_of(text, m.start(1)), m[1]) for m in MADE.finditer(text)]


def faults(root):
    everything = files(root, (".py", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".go", ".sql", ".sh", ".json", ".html", ".yml", ".yaml", ".toml"), tests=True)
    code = {name: parted(name, text)[0] for name, text in everything.items()}
    said = collections.Counter(word for text in code.values() for word in WORD.findall(text))
    for name in files(root):
        in_package = os.path.isfile(os.path.join(root, name.split("/")[0], "package.py"))      # its installer takes every class of its folders
        ends, text = os.path.splitext(name)[1], code[name]
        for place, made in made_in(name, text):
            if said[made] == 1 and not (in_package and made[0].isupper()) and not CALLED_BY_ITSELF.match(made): yield "%s:%d" % (name, place), "nobody uses %s" % made, made
        blocks = [(m.start(2), m[2]) for m in TABLE.finditer(text)] if ends == ".sql" else [(0, text)] if "__tablename__" in text else []
        for begin, block in blocks:
            for m in COLUMN[ends].finditer(block):
                if said[m[1]] == 1: yield "%s:%d" % (name, line_of(text, begin + m.start(1))), "no line names the column %s but the one that makes it" % m[1], m[1]
    pages = files(root, ("README.md",), tests=True)
    for name in files(root):
        folder, last = os.path.dirname(name), os.path.basename(name)
        above = " ".join(pages.get("/".join(filter(None, [*folder.split("/")[:n], "README.md"])), "") for n in range(len(folder.split("/")) + 1))
        many = [w.rsplit("/", 1)[-1] for w in re.findall(r"`([^`\s]*\*[^`\s]*)`", above)]      # `brain_*.js` names each of them
        if last not in ("__init__.py", "package.py") and not re.search(r"(?<![\w-])%s(?!\w)" % re.escape(last), above) and not any(fnmatch.fnmatchcase(last, w) for w in many): yield name + ":1", "no README says why it is there", (last, "unnamed")
    for name, text in pages.items():
        folder = os.path.join(root, os.path.dirname(name))
        for m in NAMED.finditer(text):
            for of in re.findall(r"`([\w./-]+\.\w+)`", m[1]):
                if A_FILE.search(of) and not any(os.path.exists(os.path.join(at, of)) for at in (folder, root, os.path.dirname(folder))) and not under(folder, of):
                    yield "%s:%d" % (name, line_of(text, m.start())), "names %s, which is not there" % of, of


def under(folder, of):
    """a README may name a file of a folder below it by its name alone"""
    return any(os.path.basename(of) in its for at, _, its in os.walk(folder) if "node_modules" not in at)


if __name__ == "__main__": tell(faults, "everything is used, every file is named in a README, and every README names only what is there")
