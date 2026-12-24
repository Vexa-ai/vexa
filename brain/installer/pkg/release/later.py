"""Rights that move later, by what a release brings: a tool each time it is used, a type with every record of it.

The brain's answer lists whose rights move with the install itself. It cannot list these, so the author is told which records bring them.
"""
import json

LINKS = {1, 2, 3, 4, 6, 7, "member", "see", "change", "grant", "owned_by", "same_as", "keeps"}     # by code or by name: links that carry a right
FILED = {5, "in"}                                                  # filed in a collection, a record is seen by whoever sees the collection
OF_A_TYPE = ("access", "written_by", "read_from", "included")      # what in a type decides who sees, changes and reads its records
WHO_MADE_IT = {"access": {"see": "the person", "change": "the person"}}


def rights_of_tool(tool) -> list[str]:
    """Which rights its use may move, or whose it runs with. A step that is not understood is said, never passed over."""
    found = {word for word in ("lease", "run_as") if tool.get(word)}
    calls = tool.get("calls")
    for step in calls if isinstance(calls, list) else [None]:
        if not isinstance(step, dict):
            found.add("a step that is not understood")
        elif step.get("op") == "grant" or step.get("op") in ("link", "unlink") and step.get("kind") in LINKS:
            found.add("%s %s" % (step["op"], step.get("kind")))
        elif step.get("op") in ("link", "unlink") and step.get("kind") in FILED and not own_account(step.get("dst")):
            found.add("%s in %s" % (step["op"], json.dumps(step.get("dst"))))
        elif step.get("op") == "connection":
            found.add("a connection")
    return sorted(found)


def own_account(target):
    """The caller's own account collection: filing there moves nobody else's sight"""
    return isinstance(target, dict) and set(target) == {"$account"}


def rights_of_type(body) -> dict:
    """What it says of who sees, changes and reads its records; empty when that is only the person who made one"""
    says = {word: body[word] for word in OF_A_TYPE if body.get(word)}
    return {} if says == WHO_MADE_IT else says


def rights_moved(old, new) -> list[str]:
    """The words of a type about rights that differ from those in force"""
    return [word for word in OF_A_TYPE if old.get(word) != new.get(word)]
