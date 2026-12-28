"""Where things are, for pkg's tests, and `import pkg` made to work from any of them.

    OPEN       brain/: the core, the installer
    INSTALLER  brain/installer: pkg
    PACKAGES   the packages folder the caller names (PKG_PACKAGES, pkg.corepath.packages_root()): one folder per package, <layer>_<name>
    SAMPLES    installer/pkg/tests/packages: Sample, the package the tests install on Base and Shell
    SMALL      installer/pkg/tests/small: a Base and a Shell with only what Starter needs, and the plain page that alone.py --page shows
    FULL       installer/pkg/tests/full: a Base, a Shell and packages on them that use every part of the package language
"""
import atexit, os, shutil, sys, tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
INSTALLER = os.path.dirname(os.path.dirname(TESTS))                  # brain/installer/pkg/tests -> brain/installer
OPEN = os.path.dirname(INSTALLER)
SAMPLES = os.path.join(TESTS, "packages")
SMALL = os.path.join(TESTS, "small")
FULL = os.path.join(TESTS, "full")

# The sign-ins and the install log stand in the home folder: each run of a test has a home of its own.
if not os.environ.get("PKG_TESTS_HOME"):
    os.environ["PKG_TESTS_HOME"] = os.environ["HOME"] = tempfile.mkdtemp(prefix="pkg-tests-home-")
    atexit.register(shutil.rmtree, os.environ["HOME"], ignore_errors=True)

if INSTALLER not in sys.path:
    sys.path.insert(0, INSTALLER)

from pkg import packages_root  # noqa: E402

PACKAGES = packages_root()


def used_range(folder, used, root=PACKAGES):
    """the range a package of the packages folder or of the samples declares for a package it uses ("^2.0"), read from its package.py,
    so a test names the range the tree declares and never types it (a new major of the used package moves no test)"""
    from pkg.read import from_disk
    from pkg.words import read_package as load
    return load(folder, from_disk(root, SAMPLES)(folder)).line["uses"][used]


def tree_range(folder, root=PACKAGES):
    """"^<version>" of a package as root (the packages folder, or FULL) holds it: the range a test's own package uses it by, read from the tree"""
    from pkg.read import from_disk
    from pkg.words import read_package as load
    return "^" + load(folder, from_disk(root)(folder)).line["version"]
