"""Copies on this machine of records the brain has given, so that a large one is not brought twice.

A copy says nothing by itself. The brain is asked in every run at which revision a record stands, and a copy is used only when it is of
that very revision: the same id, revision, writer and time. One that is missing, older, damaged, or that others on this machine could
read or write, is passed over, and the record is brought. A copy that cannot be written is no fault: the next run brings it again.

A copy is of what one person may see at one brain, so each brain has a folder, and each person one inside it.
"""
import hashlib
import json
import os
import re
import stat
import threading
import time
import urllib.parse

A_PERSON = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
A_COPY = re.compile(r"[0-9a-f]{64}(\.[0-9]+\.[0-9]+\.tmp)?")
UNUSED = 30 * 24 * 3600           # seconds after its last use that a copy goes
CEILING = 512 << 20               # bytes all copies of this machine may take; beyond it the least lately used go


def place():
    """The folder of the copies. It holds nothing that cannot be brought again, and it is not in home(), which may last for one run only"""
    return os.environ.get("VEXA_PKG_COPIES") or os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"), "pkg")


def revision(node):
    """What a copy must share with the record as the brain has it now, or None when the answer does not say it"""
    said = [node.get("id"), node.get("rev"), node.get("by"), node.get("at")]
    return None if None in said else said


class Copies:
    def __init__(self, origin, person):
        if not A_PERSON.fullmatch(str(person)):
            raise ValueError("not the id of a person")
        self.folder = os.path.join(place(), urllib.parse.urlsplit(origin).netloc.replace(":", "_"), person)

    def path(self, key):
        return os.path.join(self.folder, hashlib.sha256(key.encode("utf-8", "surrogatepass")).hexdigest())

    def get(self, key, at):
        """The text of the record at a key as it was at this revision, or None"""
        try:
            with os.fdopen(os.open(self.path(key), os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
                about = os.fstat(f.fileno())
                if not stat.S_ISREG(about.st_mode) or about.st_mode & 0o077 or about.st_uid != os.getuid():
                    return None
                seal, _, held = f.read().partition(b"\n")
            if hashlib.sha256(held).hexdigest().encode() != seal:
                return None
            of, text = json.loads(held)
            if of != [key, at] or not isinstance(text, str):
                return None
            os.utime(self.path(key))
        except (OSError, ValueError, TypeError):
            return None
        return text

    def put(self, key, at, text):
        """Written whole or not at all, as the sign-ins are: under a name of its own, which then becomes the copy's"""
        path = self.path(key)
        tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())
        try:
            os.makedirs(place(), mode=0o700, exist_ok=True)
            os.makedirs(self.folder, mode=0o700, exist_ok=True)
            held = json.dumps([[key, at], text]).encode()
            with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600), "wb") as f:
                f.write(hashlib.sha256(held).hexdigest().encode() + b"\n" + held)
            os.replace(tmp, path)
        except OSError:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def drop_unused(self):
        """Without the copies that nothing used for a month, of every brain and person on this machine: an ended package's, an old
        release's, half of one that broke off, or one whose reader lost the right to it. Beyond CEILING bytes the least lately used go
        too. Only what has the name of a copy goes, and nothing in a folder that a link leads to."""
        kept, now = [], time.time()
        for brain in folders(place()):
            for person in folders(brain):
                for one in folders(person, copies=True):
                    try:
                        about = one.stat(follow_symlinks=False)
                        if about.st_mtime < now - UNUSED:
                            os.remove(one.path)
                        else:
                            kept.append((about.st_mtime, about.st_size, one.path))
                    except OSError:
                        continue
        total = sum(size for _, size, _ in kept)
        for _, size, path in sorted(kept):
            if total <= CEILING:
                break
            try:
                os.remove(path)
                total -= size
            except OSError:
                continue


def folders(path, copies=False):
    """The folders in a folder, or with `copies` its copies; none behind a link, none when it cannot be read"""
    try:
        if os.path.islink(path):
            return []
        if copies:
            return [one for one in os.scandir(path) if A_COPY.fullmatch(one.name) and one.is_file(follow_symlinks=False)]
        return [one for one in os.scandir(path) if one.is_dir(follow_symlinks=False)]
    except OSError:
        return []
