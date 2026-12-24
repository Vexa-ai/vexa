"""Optional local dry-run handshake. The launcher owns authorization."""
import array
import fcntl
import hashlib
import json
import os
import re
import socket
import stat
import subprocess
import sys
from contextlib import contextmanager

from .corepath import OPEN
from .load import Refused

TREE = os.path.basename(OPEN)          # this tree's folder under the top: it holds installer/pkg/, core/ and shared/
LINKS = {TREE + "/core/tests/runner/root/" + name for name in (".venv", "fixtures", "results", "stand")}
ROOTS = (TREE + "/installer/pkg", TREE + "/core", TREE + "/shared/contracts")
REQUIRED = {"--hot", "--all", "--no-tests", "--dry-run", "--brain"}
ALLOWED = REQUIRED | {"--bump", "--skip", "--wait"}


def require(ok):
    if not ok:
        raise Refused("invalid preparation channel or changed install snapshot")


@contextmanager
def channel(raw):
    require(raw.isascii() and raw.isdecimal() and len(raw) <= 9 and int(raw) > 2)
    fd = int(raw)
    try:
        os.set_inheritable(fd, False)
        sock = socket.socket(fileno=fd)
    except OSError:
        try:
            os.close(fd)
        except OSError:
            pass
        raise Refused("invalid preparation descriptor") from None
    with sock:
        require(sock.family == socket.AF_UNIX and sock.type == socket.SOCK_STREAM)
        sock.settimeout(180)  # allow the launcher its full 120 s issuance window plus snapshot validation
        yield sock


def validate(named, words, top):
    require(sys.dont_write_bytecode and REQUIRED <= named.keys() <= ALLOWED)
    require(len(words) == 1 and os.path.isabs(words[0]))
    root = os.path.realpath(words[0])
    require(os.path.commonpath([root, top]) == top and root != top and os.path.basename(root) == "packages")
    require(os.path.normpath(words[0]) == words[0] and not os.path.islink(words[0]))
    require(not os.path.islink(os.path.dirname(words[0])) and os.path.realpath(os.path.dirname(os.path.dirname(words[0]))) == top)
    require(os.path.relpath(root, top).split(os.sep)[0] not in (TREE, ".git"))
    require(os.environ.get("PKG_PACKAGES") == words[0] and os.getcwd() == os.path.join(top, TREE, "installer"))
    require(re.fullmatch("[0-9a-f]{40}", os.environ.get("VEXA_PKG_BASE", "")))


def digest(top, head, asked, skip, entries):
    payload = [1, top, head, sorted(asked), sorted(skip), sorted(entries)]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode("ascii")).hexdigest()


def snapshot(top, asked, skip):
    def git(*args):
        return subprocess.check_output(["git", "-C", top, *args], stderr=subprocess.DEVNULL)

    def visit(directory, prefix):
        for name in os.listdir(directory):
            path = prefix + "/" + name
            mode = os.stat(name, dir_fd=directory, follow_symlinks=False).st_mode
            if stat.S_ISDIR(mode):
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                try:
                    visit(child, path)
                finally:
                    os.close(child)
                continue
            if stat.S_ISLNK(mode):
                require(path in LINKS and git("ls-tree", head, "--", path).startswith(b"120000 blob "))
                target = os.fsencode(os.readlink(name, dir_fd=directory))
                require(git("cat-file", "blob", head + ":./" + path) == target)   # ./: relative to top, which need not be the repository root
                entries.append([path, "l", hashlib.sha256(target).hexdigest()])
                continue
            require(stat.S_ISREG(mode))
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            try:
                require(stat.S_ISREG(os.fstat(fd).st_mode))
                h = hashlib.sha256()
                for chunk in iter(lambda: os.read(fd, 1 << 20), b""):
                    h.update(chunk)
                entries.append([path, "f", h.hexdigest()])
            finally:
                os.close(fd)

    head = os.environ["VEXA_PKG_BASE"]
    require(git("rev-parse", "HEAD").strip() == head.encode("ascii"))
    require(git("rev-parse", "--abbrev-ref", "HEAD").strip() == b"HEAD")
    entries = []
    for prefix in ROOTS + (os.path.relpath(os.path.realpath(os.environ["PKG_PACKAGES"]), top),):
        root = os.path.join(top, prefix)
        require(os.path.realpath(root) == root)
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            visit(fd, prefix)
        finally:
            os.close(fd)
    require({path for path, kind, _ in entries if kind == "l"} == LINKS)
    return digest(top, head, asked, skip, entries)


def receive(sock):
    rights = array.array("i")
    try:
        data, control, flags, _ = sock.recvmsg(2, socket.CMSG_SPACE(256 * rights.itemsize),
                                              getattr(socket, "MSG_CMSG_CLOEXEC", 0))
        for level, kind, value in control:
            if (level, kind) == (socket.SOL_SOCKET, socket.SCM_RIGHTS):
                rights.frombytes(value[:len(value) - len(value) % rights.itemsize])
        for fd in rights:
            os.set_inheritable(fd, False)
        require(data == b"K" and not flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC))
        require(len(control) == len(rights) == 1 and len(control[0][2]) == rights.itemsize)
        fd = rights[0]
        meta = os.fstat(fd)
        require(stat.S_ISREG(meta.st_mode) and fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY)
        require(0 < meta.st_size <= 65536)
        value = os.pread(fd, meta.st_size + 1, 0)
        require(len(value) == meta.st_size and value.isascii() and value.strip() and not value.strip().split()[1:])
        return value.strip().decode("ascii")
    finally:
        for fd in rights:
            os.close(fd)


def ready(sock, fingerprint, precompile_s):
    row = {"v": 1, "ready": True, "sha256": fingerprint, "precompile_s": precompile_s}
    message = json.dumps(row, separators=(",", ":")).encode("ascii") + b"\n"
    require(len(message) <= 1024)
    sock.sendall(message)
    return receive(sock)
