"""A zipped answer is unzipped, up to a size (pkg/send/transport.py)"""
import sys

failures = 0


def check(what, ok, got=None):
    global failures
    print(("ok   " if ok else "FAIL ") + what + ("" if ok else " %r" % (got,)))
    failures += not ok


import gzip                                                          # noqa: E402
import where                                                         # noqa: E402,F401  (makes `import pkg` work)
from pkg.send import transport                                       # noqa: E402
check("a gzipped answer is unzipped", transport.unzipped({"Content-Encoding": "gzip"}, gzip.compress(b"{}")) == b"{}")
try:
    transport.unzipped({"Content-Encoding": "gzip"}, gzip.compress(b"0" * (transport.ANSWER_MAX + 1)))
    check("an answer unzipping past ANSWER_MAX is refused", False)
except transport.Unparsed:
    check("an answer unzipping past ANSWER_MAX is refused", True)

print("unzip: %d failed" % failures)
sys.exit(1 if failures else 0)
