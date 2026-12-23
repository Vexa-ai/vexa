"""the core's files as the package tools read them, and where Vexa's content is.

core_path: brain/core (this tree's own core/, beside installer/).
packages_root / seed_root: the packages pkg installs and checks, and the dev stand's seed. Nothing in brain/ names where they live
(nothing in brain/ names another tree): the caller says so with PKG_PACKAGES / PKG_SEED (absolute folders);
unset, <top>/packages and <top>/stand-seed beside brain/, which a caller with its content elsewhere must set."""
import os

INSTALLER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # brain/installer: pkg/, and where `python3 -m pkg` runs
OPEN = os.path.dirname(INSTALLER)                                      # brain/: core/, installer/, shared/
BRAIN = OPEN                                                           # the old name: the core's parent
TOP = os.path.dirname(OPEN)


def core_path(*parts):
    return os.path.join(OPEN, "core", *parts)


def contract_path(*parts):
    return os.path.join(OPEN, "shared", "contracts", *parts)


def packages_root():
    return os.path.abspath(os.environ.get("PKG_PACKAGES") or os.path.join(TOP, "packages"))


def seed_root():
    return os.path.abspath(os.environ.get("PKG_SEED") or os.path.join(TOP, "stand-seed"))
