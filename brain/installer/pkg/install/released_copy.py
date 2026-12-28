"""pkg.install.released_copy · the installer's own tree, named file by file, for a copy that carries no git history.

What an install writes is judged by the installer that was reviewed, so it writes only from files that are known. In a git work tree the history says so
(install/boundary.py). A released copy says it with release.json at its top: the build it was released as, and the sha256 of every file.

    python3 -m pkg.install.released_copy <build>      run in brain/installer of an exported copy, write release.json. <build> names it: each
                                        release this installer makes says which build made it.

The list guards against a tree edited or mixed by mistake. It is no signature: who can write the tree can write the list."""
import hashlib
import json
import os
import sys

from pkg import OPEN

NAME = "release.json"


class Differs(Exception):
    pass


def files(top):
    """{path under top: sha256}, but the list itself and Python's caches; a link counts as what it says, never as what it leads to"""
    out = {}
    for folder, inner, names in os.walk(top):
        links = [n for n in inner if os.path.islink(os.path.join(folder, n))]
        inner[:] = [n for n in inner if n != "__pycache__" and n not in links]
        for name in names + links:
            path = os.path.join(folder, name)
            rel = os.path.relpath(path, top).replace(os.sep, "/")
            if rel == NAME or name.endswith(".pyc"):
                continue
            if os.path.islink(path):
                data = b"link " + os.fsencode(os.readlink(path))
            else:
                with open(path, "rb") as f:
                    data = f.read()
            out[rel] = hashlib.sha256(data).hexdigest()
    return out


def read(top=OPEN):
    """the list as written, or None when this copy has none"""
    try:
        with open(os.path.join(top, NAME), encoding="utf-8") as f:
            listed = json.load(f)
    except FileNotFoundError:
        return None
    except ValueError:
        raise Differs("%s is not a release list" % NAME)
    if not isinstance(listed, dict) or not isinstance(listed.get("files"), dict) or not isinstance(listed.get("build"), str):
        raise Differs("%s is not a release list" % NAME)
    return listed


def check(top=OPEN):
    """None when the tree holds exactly the files its list names; else Differs, naming the first that is not so"""
    listed = read(top)
    if listed is None:
        raise Differs("%s is no git work tree and has no %s" % (top, NAME))
    have = files(top)
    other = sorted(p for p in have.keys() | listed["files"].keys() if have.get(p) != listed["files"].get(p))
    if other:
        raise Differs("%d files differ from the release %s (first: %s)" % (len(other), listed["build"], other[0]))


def build_of(top=OPEN):
    """The build this copy was released as; Differs when a file of it was changed since"""
    check(top)
    return read(top)["build"]


def write(build, top=OPEN):
    with open(os.path.join(top, NAME), "w", encoding="utf-8") as f:
        json.dump({"build": build, "files": files(top)}, f, indent=1, sort_keys=True)
        f.write("\n")


if __name__ == "__main__":
    from pkg.install import work_tree
    if len(sys.argv) != 2 or not sys.argv[1].strip():
        sys.exit(__doc__)
    if work_tree(OPEN):
        sys.exit("REFUSED: %s is a git work tree, whose history already names its files: export it first" % OPEN)
    write(sys.argv[1].strip())
