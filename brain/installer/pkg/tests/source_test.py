"""pkg/source.py: --hot's boundary, packages_only(). Run: python3 installer/pkg/tests/source_test.py"""
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from pkg import source  # noqa: E402

failed = 0


def check(name, cond):
    global failed
    print(("ok   " if cond else "FAIL ") + name)
    failed += 0 if cond else 1


def sh(cwd, *a):
    subprocess.run(a, cwd=cwd, check=True, capture_output=True)


def refused(roots):
    try:
        source.packages_only(roots)
    except source.NotMain as e:
        return str(e)


with tempfile.TemporaryDirectory() as d:
    origin, work, other = os.path.join(d, "origin.git"), os.path.join(d, "work"), os.path.join(d, "other")
    sh(d, "git", "init", "-q", "--bare", "-b", "main", origin)
    sh(d, "git", "clone", "-q", origin, work)
    os.environ["PKG_PACKAGES"] = os.path.join(work, "packages")      # the packages folder, as the caller names it (pkg.corepath)
    g = lambda *a: sh(work, "git", "-c", "user.name=t", "-c", "user.email=t@t", *a)
    pk = os.path.join(work, "packages", "1_a"); os.makedirs(pk); open(os.path.join(pk, "a.py"), "w").write("a = 1\n")
    os.makedirs(os.path.join(work, "open", "pkg")); open(os.path.join(work, "open", "pkg", "hot.py"), "w").write("x = 1\n")
    g("add", "."); g("commit", "-qm", "one"); g("push", "-q", "origin", "main"); sh(d, "git", "clone", "-q", origin, other)
    check("a tree at main: installs", refused([pk]) is None)
    open(os.path.join(pk, "a.py"), "w").write("a = 2\n"); open(os.path.join(pk, "new.py"), "w").write("n = 1\n")
    check("its package edited and a file added, uncommitted: installs", refused([pk]) is None)
    g("add", "."); g("commit", "-qm", "two")
    check("committed on top, not pushed: installs", refused([pk]) is None)
    o = lambda *a: sh(other, "git", "-c", "user.name=t", "-c", "user.email=t@t", *a)
    open(os.path.join(other, "open", "pkg", "hot.py"), "w").write("x = 2\n"); o("commit", "-qam", "pkg moves"); o("push", "-q", "origin", "main")
    open(os.path.join(other, "packages", "1_a", "a.py"), "w").write("a = 9\n"); o("commit", "-qam", "a moves"); o("push", "-q", "origin", "main")
    g("fetch", "-q", "origin", "main")
    check("main moved, pkg/ and the package itself, and the tree never pulled: installs (nothing asks main's history)", refused([pk]) is None)
    open(os.path.join(work, "open", "pkg", "hot.py"), "w").write("x = 3\n")
    m = refused([pk]) or ""
    check("pkg/ edited in the tree: refused by name", "package files only" in m and "open/pkg/hot.py" in m)
    sh(work, "git", "checkout", "-q", "--", "open/pkg/hot.py")
    open(os.path.join(work, "stray.txt"), "w").write("s\n")
    check("an untracked file outside the packages folder: refused", "stray.txt" in (refused([pk]) or ""))
    os.remove(os.path.join(work, "stray.txt"))
    plain = os.path.join(work, "packages", "plain")
    os.makedirs(plain)
    open(os.path.join(plain, "module.py"), "w").write("x = 1")
    check("plain directory without a manifest refused", "plain/module.py" in (refused([pk]) or ""))
    open(os.path.join(plain, "package.py"), "w").write("x = 1")
    check("plain package with a manifest accepted", refused([pk]) is None)
    # a packages folder set wrong never lets the installer, the core or a deploy tool through
    open(os.path.join(work, "open", "pkg", "hot.py"), "w").write("x = 4\n")
    os.environ["PKG_PACKAGES"] = os.path.join(work, "open")
    check("PKG_PACKAGES=<top>/open, pkg/ edited: refused (only <n>_<name>/ folders are package data)", "open/pkg/hot.py" in (refused([pk]) or ""))
    os.environ["PKG_PACKAGES"] = work
    check("PKG_PACKAGES=<top>: refused (the top lies inside it)", "holds" in (refused([pk]) or ""))
    os.environ["PKG_PACKAGES"] = os.path.dirname(source.OPEN)
    check("PKG_PACKAGES around pkg's own tree: refused", "holds" in (refused([pk]) or ""))
    sh(work, "git", "checkout", "-q", "--", "open/pkg/hot.py")
    os.makedirs(os.path.join(work, "app", "infra")); open(os.path.join(work, "app", "infra", "tool"), "w").write("t\n")
    os.environ["PKG_PACKAGES"] = os.path.join(work, "app")
    check("PKG_PACKAGES=<top>/app, a deploy file added: refused", "package files only" in (refused([pk]) or ""))
    import shutil; shutil.rmtree(os.path.join(work, "app"))
    os.environ["PKG_PACKAGES"] = os.path.join(work, "packages")
    g("checkout", "-q", "--orphan", "alone"); g("commit", "-qm", "alone", "--allow-empty")
    check("HEAD with no history shared with main: refused", "shares no history" in (refused([pk]) or ""))

print("source: %d failed" % failed)
sys.exit(1 if failed else 0)
