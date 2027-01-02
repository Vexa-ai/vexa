"""What holds Nodes together: a Group, and a Collection.

A Group that a Package brings is for its own Automations. It is closed: nobody joins it, and whoever keeps the Group where the Package is installed limits the Package there.
What the Automations work with lies in it too (`reached`). A Group that is there already and that no install made is taken over by none: that the core refuses.
Who sees the Nodes of a Collection is said by the Group where they stand, and not by it."""
import re

from installer.read.values import Call
from installer.to_nodes.names import SETUP, node

KEY = re.compile(r"[a-z][a-z0-9_-]*(:[A-Za-z0-9_./-]+)+")


def group_nodes(names):
    """A Group is filed in nothing: the core lists it in the Setup of its Package by itself"""
    out = []
    for word in names.package.of("Group"):
        said, name = word.said, names.node_name(names.name_of(word), word.where)
        if not KEY.fullmatch(name): word.refuse('key is a name such as "notes:group"')
        if said.get("text") is not None and not (isinstance(said["text"], str) and 0 < len(said["text"]) <= 1000): word.refuse("text says in at most 1000 letters what it is for")
        if said.get("members") != [Call("own_identity")]: word.refuse("members = [own_identity()] and nobody else: no person is in a Group of a Package")
        if not names.package.of("Automation"): word.refuse("own_identity() is in it, and this Package has no Automation")
        body = {"kind": "Group", "name": said.get("name") or word.name, **({"text": said["text"]} if said.get("text") else {})}
        out.append({**node(name, body), "rights": [{"right": "change", "who": names.runs_as}]})
    return out


def reached(names):
    """-> the links by which a Node lies in the Groups of the Automations too: only there may they read it, and change it, as themselves. What they do for a person they do by
    that person's Grant"""
    return [("lies_in", names.mark(names.name_of(word), word.where)) for word in names.package.of("Group")]


def collection_nodes(names): return [collection_node(word, names) for word in names.package.of("Collection")]


def collection_node(word, names):
    said = word.said
    if said.get("name") is not None and not (isinstance(said["name"], str) and said["name"].strip()): word.refuse("name is what it is called")
    if said.get("each") not in (None, True): word.refuse("each = True, or leave it out")
    body = {"kind": "Collection", "name": said.get("name") or word.name, **({"each": True} if said.get("each") else {})}
    return node(names.node_name(names.name_of(word), word.where), body, inside=[SETUP], links=[] if said.get("each") else reached(names))
