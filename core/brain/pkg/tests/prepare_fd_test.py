"""Offline handshake checks. No external credential or network access."""
import array
import hashlib
import json
import os
import socket
import tempfile
from pathlib import Path
from unittest.mock import patch

from where import OPEN
from pkg import prepare_fd as prep
from pkg.load import Refused


def refused(fn):
    try:
        fn()
    except Refused:
        return
    raise AssertionError("an invalid handoff was accepted")


def sha(data):
    return hashlib.sha256(data).hexdigest()


entries = [["open/pkg/example.py", "f", sha(b"")], ["app/packages/1_alpha/package.py", "f", sha(b"x\n")]]   # the digest is over the names as given
fingerprint = prep.digest("/tmp/example", "a" * 40, ["alpha"], ["beta"], entries)
assert fingerprint == "5099cf177601f0ba5dc6db7dd0e9638a69fe0ece943dae3cff52950d343d8a81"


def exchange(marker, fds):
    left, right = socket.socketpair()
    with left, right:
        rights = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))] if fds else []
        left.sendmsg([marker], rights)
        value = prep.ready(right, fingerprint, 1.5)
        row = left.recv(1025)
        assert len(row) <= 1024 and row.endswith(b"\n")
        assert json.loads(row) == {"v": 1, "ready": True, "sha256": fingerprint, "precompile_s": 1.5}
        return value


with tempfile.TemporaryDirectory() as tmp:
    top = Path(tmp).resolve()
    for folder in [*prep.ROOTS[::-1], "content/packages"]:
        (top / folder).mkdir(parents=True)
    file = top / prep.ROOTS[0] / "example.py"
    file.write_bytes(b"fixture")
    with file.open("rb") as f, file.open("rb+") as rw:
        assert exchange(b"K", [f.fileno()]) == "fixture"
        refused(lambda: exchange(b"N", [f.fileno()]))
        refused(lambda: exchange(b"K", []))
        refused(lambda: exchange(b"K", [rw.fileno()]))
        refused(lambda: exchange(b"K", [f.fileno()] * 2))
        refused(lambda: exchange(b"K", [f.fileno()] * 20))
    with patch.dict(os.environ, PKG_PACKAGES=str(top / "content/packages"), VEXA_PKG_BASE="a" * 40), \
         patch.object(prep, "LINKS", set()), patch.object(prep.subprocess, "check_output", side_effect=lambda argv, **kw: b"HEAD" if "--abbrev-ref" in argv else b"a" * 40):
        capture = lambda: prep.snapshot(str(top), ["alpha"], [])
        before = capture()
        file.write_bytes(b"changed")
        assert before != capture()
        (top / "content/packages/link").symlink_to(file)
        refused(capture)
