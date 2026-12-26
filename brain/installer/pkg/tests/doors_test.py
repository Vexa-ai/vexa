"""Of the folders in pkg/README.md's table each uses only the ones above it, and from outside only a folder's __init__ is used."""
import ast
import os
import re
import sys
import unittest

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRAIN = os.path.dirname(os.path.dirname(PKG))
sys.path.insert(0, os.path.dirname(PKG))
NAMES_KEPT = "old_names.py"          # for tests written against older names: it looks inside by design


def order():
    with open(os.path.join(PKG, "README.md"), encoding="utf-8") as f:
        return re.findall(r"^\| `(\w+)/` \|", f.read(), re.M)


def imports(path, inside):
    """(folder, what it takes from there or None, line) of every import from a folder of pkg; `inside`: the packages the file itself is in"""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            base = inside[:len(inside) - node.level + 1] if node.level else []
            where = base + (node.module.split(".") if node.module else [])
            whole = [where + [name.name] for name in node.names] if where[:1] == ["pkg"] and len(where) < 3 else [where]
        elif isinstance(node, ast.Import):
            whole = [name.name.split(".") for name in node.names]
        else:
            continue
        for one in whole:
            if one[0] == "pkg" and len(one) > 1:
                yield one[1], one[2] if len(one) > 2 else None, node.lineno


def door(folder):
    """What a folder's __init__ names: from outside no other word is taken"""
    with open(os.path.join(PKG, folder, "__init__.py"), encoding="utf-8") as f:
        body = ast.parse(f.read()).body
    named = {name.asname or name.name for node in body if isinstance(node, (ast.Import, ast.ImportFrom)) for name in node.names}
    named |= {node.name for node in body if isinstance(node, (ast.FunctionDef, ast.ClassDef))}
    return named | {to.id for node in body if isinstance(node, ast.Assign) for to in node.targets if isinstance(to, ast.Name)}


def sources():
    """(path, the folder of pkg it is in or None, its packages) of all code but tests"""
    for top in (PKG, os.path.join(BRAIN, "installer", "doubles"), os.path.join(BRAIN, "shared", "stand", "fixtures", "dev-stand")):
        for directory, dirs, names in os.walk(top):
            dirs[:] = [one for one in dirs if one not in ("tests", "__pycache__")]
            for name in names:
                if name.endswith(".py") and name != NAMES_KEPT:
                    parts = ["pkg", *os.path.relpath(directory, PKG).split(os.sep)] if top == PKG and directory != PKG else ["pkg"] if top == PKG else []
                    yield os.path.join(directory, name), parts[1] if len(parts) > 1 else None, parts


class Doors(unittest.TestCase):
    def test_the_table_names_every_folder(self):
        there = {one for one in os.listdir(PKG) if os.path.isfile(os.path.join(PKG, one, "__init__.py"))}
        self.assertEqual(set(order()), there)

    def test_each_folder_uses_the_ones_above_it_through_their_door(self):
        rank, wrong, seen = {name: at for at, name in enumerate(order())}, [], 0
        doors = {name: door(name) for name in rank}
        for path, own, parts in sources():
            for folder, module, line in imports(path, parts):
                if folder not in rank or folder == own:
                    continue
                seen += 1
                where = "%s:%d" % (os.path.relpath(path, BRAIN), line)
                if module and module not in doors[folder]:
                    wrong.append("%s goes past the door of %s" % (where, folder))
                if own and rank[folder] > rank[own]:
                    wrong.append("%s: %s uses %s, which stands below it" % (where, own, folder))
        self.assertGreater(seen, 20)
        self.assertEqual(wrong, [])


if __name__ == "__main__":
    unittest.main()
