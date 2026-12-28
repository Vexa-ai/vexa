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
@functools.cache
def core_body_max():
    """the most bytes of one request body the core takes (core/api/records/operations.py BODY_MAX), read from the pinned source"""
    with open(core_path("api", "records", "operations.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and [getattr(t, "id", None) for t in node.targets] == ["BODY_MAX"]:
            return eval(compile(ast.Expression(node.value), "BODY_MAX", "eval"), {"__builtins__": {}})   # a constant of our own core
    raise ValueError("core/api/records/operations.py sets no BODY_MAX")


def core_kinds():
    """the core's own kinds (core/api/records/kinds.py CORE_KINDS, read from the pinned source), what it reads of every Setup, and
    Connection, the record an install writes for each outside service a package declares"""
    with open(core_path("api", "records", "kinds.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and [getattr(t, "id", None) for t in node.targets] == ["CORE_KINDS"]:
            return frozenset(ast.literal_eval(node.value.args[0])) | {"Mapping", "GlobalDeclaration", "LinkKinds", "Node", "Connection"}
    raise ValueError("core/api/records/kinds.py sets no CORE_KINDS")


PINS = (os.path.join("broker", "src", "credential_broker", "connection_pins.v1.json"),       # where a tree keeps the broker beside brain/
        os.path.join("..", "broker", "vexa_broker", "outside", "connection_pins.v1.json"))  # where it keeps it beside the tree's top


def list_path(repo=OPEN):
    """the broker's list in this tree: the file VEXA_CONNECTIONS_PINS_FILE names, else the one the broker reads here; None when the
    broker does not stand beside the installer"""
    named = os.environ.get("VEXA_CONNECTIONS_PINS_FILE")
    if named:
        return named
    return next((path for path in (os.path.join(repo, one) for one in PINS) if os.path.exists(path)), None)
