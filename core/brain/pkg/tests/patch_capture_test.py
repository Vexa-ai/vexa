"""One plan may reuse only unchanged, readable regular additions."""
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from where import OPEN
from pkg import hot

with tempfile.TemporaryDirectory() as top, patch.object(hot, "git", return_value=""):
    a, b = Path(top, "first"), Path(top, "second")
    state = {"top": top, "base": "HEAD", "untracked": [a.name, b.name]}
    a.write_bytes(b"one")
    b.write_bytes(b"\0two")
    expected = hot.patch_of(state)
    cache = {}
    with patch.object(hot.subprocess, "run", wraps=hot.subprocess.run) as run:
        assert hot.patch_of(state, cache) == expected
        assert hot.patch_of(state, cache) == expected and run.call_count == 2
        old = a.stat()
        a.write_bytes(b"two")
        os.utime(a, ns=(old.st_atime_ns, old.st_mtime_ns))
        changed = hot.patch_of(state, cache)
        assert changed != expected and run.call_count == 3
        a.chmod(0o755)
        assert hot.patch_of(state, cache) != changed and run.call_count == 4
        b.unlink()
        try:
            hot.patch_of(state, cache)
        except hot.Refused:
            pass
        else:
            raise AssertionError("cache hid a missing file")
        b.symlink_to(a)
        assert hot.patch_of(state, cache) == hot.patch_of(state)
