"""linked_filed_test.py · a linked column (Shell view.linked) may name the core's Filed link: the compiler writes "in", which the
Shell reads by link_kind=in (Shell 2.3.5); a LinkKind with a code still compiles to its code, and any other core-only one is refused.
Run from brain/: PYTHONPATH=.:core/api python3 installer/pkg/tests/linked_filed_test.py"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from where import FULL as PACKAGES
from pkg import disk
from pkg.compiler import linked_link_of, Packages
from pkg.load import Refused

fails = []


def check(name, ok, got=None):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  got %r" % (got,)))
    if not ok: fails.append(name)


pk = Packages(disk.from_disk(PACKAGES))
pkg = pk.get("spaces")
got = linked_link_of(pk, pkg, "Filed", "test")
check("Filed compiles to \"in\"", got == "in", got)
got = linked_link_of(pk, pkg, "About", "test")
check("a LinkKind with a code compiles to its code", got == 103, got)
try:
    linked_link_of(pk, pkg, "Space", "test"); check("a Type is refused", False, "not refused")
except Refused:
    check("a Type is refused", True)
print("\nlinked filed: %s" % ("all hold" if not fails else "%d FAIL" % len(fails)))
sys.exit(1 if fails else 0)
