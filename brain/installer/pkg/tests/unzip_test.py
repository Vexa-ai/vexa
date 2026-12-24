"""wire.unzipped: a gzipped answer is unzipped, bounded (rule 5's guard on an oversized input)"""
import sys

failures = 0


def check(what, ok, got=None):
    global failures
    print(("ok   " if ok else "FAIL ") + what + ("" if ok else " %r" % (got,)))
    failures += not ok


import gzip                                                          # noqa: E402
import where                                                         # noqa: E402,F401  (makes `import pkg` work)
from pkg import wire                                                 # noqa: E402
check("a gzipped answer is unzipped", wire.unzipped({"Content-Encoding": "gzip"}, gzip.compress(b"{}")) == b"{}")
try:
    wire.unzipped({"Content-Encoding": "gzip"}, gzip.compress(b"0" * (wire.UNZIPPED_MAX + 1)))
    check("an answer unzipping past UNZIPPED_MAX is refused", False)
except wire.Refused:
    check("an answer unzipping past UNZIPPED_MAX is refused", True)

print("unzip: %d failed" % failures)
sys.exit(1 if failures else 0)
