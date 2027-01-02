"""One request, in the form of shared/contracts/package. All its Packages go in together, or none."""
import uuid

from installer import Refused
from installer.to_nodes.check import of_contract

SORTS = of_contract("package/package.schema.json")["$defs"]["sort_of_change"]["enum"]


def put_in(package, nodes):
    return {"name": package.name, "version": package.version, "uses": package.uses, "rules": package.rules,
            "source": package.source, "files": package.files_kept, "nodes": nodes}


def go_back(name, version, to):
    """the Brain takes the Nodes and the files of that version itself. It comes under a new number, since numbers only go up"""
    return {"name": name, "version": version, "back_to": to}


def take_out(name): return {"name": name}


def bundle(packages, group="all", seen=None, only_these=(), decided=None):
    """With `seen` or `only_these` it is a write, and has a number of its own under which it is done once. With neither it only looks"""
    if seen and only_these: raise Refused("miswritten", "say what was seen, or which sorts of change need no look, and not both")
    strange = set(only_these) - set(SORTS)
    if strange: raise Refused("miswritten", "a sort of change is one of %s, not %s" % (", ".join(SORTS), ", ".join(sorted(strange))))
    how = {"seen": seen} if seen else {"only_these": list(only_these)} if only_these else {"try_only": True}
    if "try_only" not in how: how["request_id"] = str(uuid.uuid4())
    return {"packages": packages, "group": group, **how, **({"decided": decided} if decided else {})}


def writes(asked): return "request_id" in asked
