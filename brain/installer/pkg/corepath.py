"""the core's files as the package tools read them, and where Vexa's content is.

core_path: brain/core (this tree's own core/, beside installer/).
packages_root / seed_root: the packages pkg installs and checks, and the dev stand's seed. A caller with its own names them with
PKG_PACKAGES / PKG_SEED (absolute folders); unset, the packages are the examples of this tree (brain/packages), and the seed is
<top>/stand-seed beside brain/, which this tree does not hold."""
import ast
import functools
import os

INSTALLER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # brain/installer: pkg/, and where `python3 -m pkg` runs
OPEN = os.path.dirname(INSTALLER)                                      # brain/: core/, installer/, shared/
TOP = os.path.dirname(OPEN)


def core_path(*parts):
    return os.path.join(OPEN, "core", *parts)


def contract_path(*parts):
    return os.path.join(OPEN, "shared", "contracts", *parts)


def packages_root():
    return os.path.abspath(os.environ.get("PKG_PACKAGES") or os.path.join(OPEN, "packages"))


def seed_root():
    return os.path.abspath(os.environ.get("PKG_SEED") or os.path.join(TOP, "stand-seed"))


@functools.lru_cache(maxsize=None)
def core_kinds():
    """the core's own kinds (core/api/records/search.py CORE_KINDS, read from the pinned source), what it reads of every Setup, and
    Connection, the record an install writes for each outside service a package declares"""
    tree = ast.parse(open(core_path("api", "records", "search.py")).read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and [getattr(t, "id", None) for t in node.targets] == ["CORE_KINDS"]:
            return frozenset(ast.literal_eval(node.value.args[0])) | {"Mapping", "GlobalDeclaration", "LinkKinds", "Node", "Connection"}
    raise ValueError("core/api/records/search.py sets no CORE_KINDS")
