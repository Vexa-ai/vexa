"""The author's side: folders of packages, and each package's files as the install is sent them.

Packages sit in one or more folders (the open ones, then any others), one directory per package.
Names are stable. Legacy folders may carry the dependency layer as a numeric prefix.

A package's files are package.py and the files it names; never a README or tests/. A link that leads out of the folder is refused: what a
release holds, everyone may read.
"""
import ast
import fnmatch
import os
import re

from .line import package_line
from .modules import SECTIONS
from .values import Refused

NUMBERED = re.compile(r"^(\d+)_(.+)$")


def name_of(folder):
    """0_base -> base; a folder with no number is its own name"""
    base = os.path.basename(folder.rstrip("/"))
    numbered = NUMBERED.match(base)
    return numbered.group(2) if numbered else base


def layer_of(folder):
    numbered = NUMBERED.match(os.path.basename(folder.rstrip("/")))
    return int(numbered.group(1)) if numbered else None


def folders(*roots):
    """{package name: its folder} for every package in the roots"""
    found = {}
    for root, entry in [(r, e) for r in roots for e in sorted(os.listdir(r))]:
        folder = os.path.join(root, entry)
        if os.path.isfile(os.path.join(folder, "package.py")):
            name = name_of(folder)
            if name in found:
                raise SystemExit("two folders for package %s: %s and %s" % (name, found[name], folder))
            found[name] = folder
    return found


def from_disk(*roots):
    """files_of(name) for folders of packages: a package's files, or None when it is not there. The roots are listed once, at the
    first call; each call reads the package's files anew, so what one caller does with them never reaches another."""
    listed = {}

    def in_roots():
        if not listed:
            listed["folders"] = folders(*roots)
        return listed["folders"]

    def files_of(name):
        folder = in_roots().get(name)
        return files(folder) if folder else None
    files_of.names = lambda: in_roots().keys()   # every package in the roots: what a Type's written_by guards is read across all
    return files_of


def sources(folder):
    """Read flat sources and only sections explicitly named by the manifest."""
    out, requested = {}, {}
    for section in [""] + sorted(SECTIONS):
        if section and section not in requested:
            continue
        directory = os.path.join(folder, section)
        if not os.path.isdir(directory) or (section and os.path.islink(directory)):
            continue
        for n in sorted(os.listdir(directory)):
            if section and n not in requested[section]:
                continue
            path = os.path.join(directory, n)
            if n.endswith(".py") and os.path.isfile(path) and not os.path.islink(path):
                with open(path, "rb") as source:
                    out[os.path.join(section, n)] = source.read()
        if not section and "package.py" in out:
            try:
                tree = ast.parse(out["package.py"])
            except (ValueError, SyntaxError):
                continue  # load() reports the manifest error
            for x in tree.body:
                if isinstance(x, ast.ImportFrom) and x.level == 1 and x.module in SECTIONS:
                    requested.setdefault(x.module, set()).update(a.name + ".py" for a in x.names)
    return out


def refuse_links_out(folder):
    """Whatever the link's name is, and whether the package names it or not"""
    inside = os.path.join(os.path.realpath(folder), "")
    for directory, dirs, names in os.walk(folder):
        for n in sorted(dirs + names):
            path = os.path.join(directory, n)
            if os.path.islink(path) and not os.path.join(os.path.realpath(path), "").startswith(inside):
                raise Refused("%s: %s is a link out of the package's folder: put the file itself there" % (name_of(folder), os.path.relpath(path, folder)))


def files(folder):
    refuse_links_out(folder)
    out = sources(folder)
    named = package_line(name_of(folder), out).get("files") or ()
    for directory, dirs, names in os.walk(folder):
        dirs.sort()                           # the same order on every machine: os.walk follows the file system's
        for n in sorted(names):
            path = os.path.relpath(os.path.join(directory, n), folder)
            if n == "README.md" or path.startswith("tests/"):
                continue                      # what a folder is for, and its tests: never part of the release
            if n.endswith(".py") and path not in out:
                continue
            if any(fnmatch.fnmatch(path, pattern) for pattern in named):
                with open(os.path.join(directory, n), "rb") as f:
                    out[path] = f.read()
    return out


def layers(*roots):
    """[why a folder's number is wrong]: each package's layer is one more than the highest layer it uses; Base's is 0"""
    paths = folders(*roots)
    lines = {name: package_line(name, sources(folder)) for name, folder in paths.items()}
    expected = {}

    def layer(name, seen=()):
        if name in seen:
            raise SystemExit("packages use each other in a loop: %s" % " -> ".join(seen + (name,)))
        if name not in expected:
            used = [u.lower() for u in lines[name].get("uses") or {}]
            expected[name] = 1 + max((layer(u, seen + (name,)) for u in used if u in lines), default=-1)
        return expected[name]

    wrong = []
    for name, folder in paths.items():
        if layer_of(folder) not in (None, layer(name)):
            wrong.append("%s: layer %s, so its folder is %d_%s" % (os.path.basename(folder), layer(name), layer(name), name))
    return wrong
