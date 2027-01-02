"""What the Steps of a Tool change, and by which version of it."""
OPEN = {"op": "get", "args": ["node"]}


def by_version_read(body, word):
    """Each edit says which version was read: by one that was read before a change of somebody else, that change would be written over. For a Node that an
    input names, whoever calls says the version, in `rev`; with two such Nodes in one Tool, in `<input>_rev` for each. The Brain refuses an older one"""
    edits = [step for step in body["steps"] if step["op"] == "edit" and "each" not in step and "rev" not in step]
    by_input = {}
    for step in edits:
        if step.get("node") == OPEN: step["rev"] = {"op": "get", "args": ["rev"]}
        elif input_of(step.get("node")): by_input.setdefault(input_of(step["node"]), []).append(step)
    inputs = body["input_schema"]
    for name, steps in by_input.items():
        rev = "rev" if len(by_input) == 1 else name + "_rev"
        if rev in inputs["properties"]: word.refuse("%s is the version of the Node in %s, so name that input otherwise" % (rev, name))
        inputs["properties"][rev] = {"type": "integer", "minimum": 1, "description": "the rev that came with the Node in %s when you read it" % name}
        inputs["required"] = [*inputs["required"], rev]
        for step in steps: step["rev"] = {"op": "get", "args": ["inputs." + rev]}
    return body


def input_of(node):
    """the input that names this Node, or None"""
    path = node["args"][0].split(".") if isinstance(node, dict) and node.get("op") == "get" and node["args"] and isinstance(node["args"][0], str) else []
    return path[1] if len(path) == 2 and path[0] == "inputs" else None


def changes_the_open_node(step):
    """Whether whoever calls must be allowed to change what is open. A link asks it of the end it begins at"""
    return step["op"] in ("edit", "end", "bring_back", "add_fact") and step.get("node") == OPEN or step["op"] in ("link", "unlink") and step.get("src") == OPEN
