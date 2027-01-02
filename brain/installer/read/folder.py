"""Which files are part of a Package: all in its folder but its README.md files and its tests."""
import os

from installer import Refused

NOT_PART = {"tests", "__pycache__"}


def files_of(folder):
    """{path in the folder: bytes}. A link that leads out is refused, because whoever gets the Package may read what is in it"""
    if not os.path.isfile(os.path.join(folder, "package.py")): raise Refused("missing", "there is no package.py in %s" % folder)
    inside, out = os.path.join(os.path.realpath(folder), ""), {}
    for directory, folders, names in os.walk(folder):
        for name in folders + names:
            path = os.path.join(directory, name)
            if os.path.islink(path) and not os.path.join(os.path.realpath(path), "").startswith(inside):
                raise Refused("unsafe", "a link leads out of the folder: put the file itself there", os.path.relpath(path, folder))
        folders[:] = sorted(name for name in folders if name not in NOT_PART and not name.startswith("."))
        for name in sorted(names):
            path = os.path.join(directory, name)
            if name == "README.md" or name.startswith(".") or not os.path.isfile(path): continue
            with open(path, "rb") as file: out[os.path.relpath(path, folder)] = file.read()
    return out
