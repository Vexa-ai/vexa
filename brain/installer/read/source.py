"""A version: what it is made of, and which comes after which. It is the sum of its files, and of the installer that read them: so the same Package put in twice is one version."""
import functools
import hashlib
import os
import re

from installer import Refused
from installer.read.folder import files_of

INSTALLER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def source_of(folder): return {"files_sha256": files_sha256(files_of(folder)), "installer": installer()}


@functools.cache
def installer():
    """Another installer may make other Nodes of the same files. Its tests make none"""
    own = {}
    for folder, inside, names in os.walk(INSTALLER):
        inside[:] = [name for name in inside if name != "tests"]
        for name in names:
            if not name.endswith(".py"): continue
            with open(os.path.join(folder, name), "rb") as file: own[os.path.relpath(file.name, INSTALLER)] = file.read()
    return "files:" + files_sha256(own)


def files_sha256(files):
    whole = hashlib.sha256()
    for path in sorted(files): whole.update(path.encode() + b"\0" + files[path] + b"\0")
    return whole.hexdigest()


# ---- Its number

def numbers(version):
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)*", version or ""): raise Refused("miswritten", "a version is numbers with dots, not %r" % version)
    return tuple(int(part) for part in version.split("."))


def lies_in(version, said):
    """^1.2: 1.2 and later below 2. ^0.3.1: 0.3.1 and later below 0.4. Without the ^ that one alone"""
    have, low = numbers(version), numbers(said.removeprefix("^"))
    fixed = next((at for at, one in enumerate(low, 1) if one), len(low))              # so many of its numbers may not move
    have, low = ((*one, *[0] * (max(len(have), len(low)) - len(one))) for one in (have, low))          # 1.0 is 1
    return have >= low and have[:fixed] == low[:fixed] if said.startswith("^") else have == low


def next_version(version):
    """"1.4.2" gives "1.4.3" """
    *front, last = numbers(version)
    return ".".join(map(str, (*front, last + 1)))
