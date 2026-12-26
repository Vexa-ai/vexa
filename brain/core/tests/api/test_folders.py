"""The folders of core/api stand on one another in one order, with no way back up, and each says in its README what is in it.

  python3 core/tests/api/test_folders.py      prints what each folder stands on; needs nothing installed"""

import ast
import sys
from pathlib import Path

API = Path(__file__).resolve().parents[2] / "api"
# each folder may import only what stands before it; what it needs of a later one is a slot in its above.py, filled by server/wiring.py
ORDER = ("request", "language", "records", "signin", "connections", "runs", "tools", "mcp", "server")
# the cloud agent is a program of its own that starts the API beside itself: it stands above everything, and nothing imports it
PROGRAM = API / "runs" / "agent"


def imports(file):
    """the folder of core/api behind each import of one of them, also inside a function"""
    for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and (node.module or "").startswith("core.api"):
            if node.module == "core.api": yield from ((name.name, name.name) for name in node.names if name.name != "ports")   # below them all
            else: yield node.module.split(".")[2], node.module + "." + node.names[0].name
        elif isinstance(node, ast.Import):
            yield from ((name.name.split(".")[2], name.name) for name in node.names if name.name.startswith("core.api."))


def files(): return [f for f in sorted(API.rglob("*.py")) if PROGRAM not in f.parents and f.parent != API]


def stands_on():
    """folder -> the other folders it imports"""
    found = {name: set() for name in ORDER}
    for f in files(): found[f.relative_to(API).parts[0]] |= {name for name, _ in imports(f)} - {f.relative_to(API).parts[0]}
    return found


def wrong():
    out = []
    here = {p.name for p in API.iterdir() if p.is_dir() and p.name != "__pycache__"}
    if here != set(ORDER): out.append("the folders are %s, the order names %s" % (sorted(here), sorted(ORDER)))
    for folder, below in stands_on().items():
        later = below - set(ORDER[: ORDER.index(folder)])
        if later: out.append("%s imports %s, which stands above it" % (folder, ", ".join(sorted(later))))
    for f in files():
        if any((module + ".").startswith("core.api.runs.agent.") for _, module in imports(f)): out.append("%s imports the cloud agent" % f.relative_to(API))
    for f in API.rglob("*.py"):
        if "fakes" in {name.name for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))) if isinstance(node, ast.ImportFrom) for name in node.names}:
            out.append("%s imports the tests' stand-ins" % f.relative_to(API))
    for folder in ORDER:
        page = API / folder / "README.md"
        text = page.read_text(encoding="utf-8") if page.exists() else ""
        listed = {line.split()[0].rstrip("/") for line in text.partition("## The tree")[2].partition("## ")[0].splitlines() if line.startswith("  ")}
        there = {p.name for p in (API / folder).iterdir() if p.name != "__pycache__"}
        if listed != there: out.append("%s: its README lists %s, the folder holds %s" % (folder, sorted(listed - there), sorted(there - listed)))
    return out


if __name__ == "__main__":
    for folder, below in stands_on().items(): print("%-12s stands on: %s" % (folder, ", ".join(sorted(below, key=ORDER.index)) or "nothing"))
    found = wrong()
    for line in found: print("FAIL " + line)
    print("folders: %s" % ("FAIL" if found else "ok"))
    sys.exit(1 if found else 0)
