"""An answer no longer than was asked for. What does not fit is named, and never cut in silence."""

import json

HEAD = ("id", "kind", "rev", "owner", "by", "at", "may_change", "may_share", "trusted", "inside_only", "stands_in", "ended", "path")   # always given: which Node, and how it stands
PIECES = ("body", "facts", "links", "rights")                                                  # they take the room in this order


def fit(answer, most):
    """* The same answer in `most` bytes. A Node whose piece does not fit has `left_out`, with the size of that piece; it is asked for again alone.
    Nodes that do not fit at all are named under `unread`, before those that stood there already."""
    if "nodes" not in answer:
        return fit_node(answer, most)
    room = most - bytes_of({**answer, "nodes": []})
    nodes, unread = [], []
    for node in answer["nodes"]:
        fitted = None if unread else fit_node(node, room)
        if fitted is None or nodes and bytes_of(fitted) > room:       # the first is always given, its head at least
            unread.append(node["id"])
            continue
        nodes.append(fitted)
        room -= bytes_of(fitted) + 2
    return {**answer, "nodes": nodes, **({"unread": [*unread, *answer.get("unread", ())]} if unread else {})}


def fit_node(node, most):
    """One Node: its head, and each piece that still fits, whole."""
    kept = {name: node[name] for name in (*HEAD, "next") if name in node}
    left_out, room = [], most - bytes_of(kept)
    for piece in PIECES:
        if piece not in node:
            continue
        size = 4 + len(piece) + 2 + bytes_of(node[piece])               # with its name
        if size <= room:
            kept[piece], room = node[piece], room - size
        else:
            left_out.append({"name": piece, "bytes": bytes_of(node[piece]), **({"fields": _sizes(node["body"])} if piece == "body" else {})})
    return {**kept, "left_out": left_out} if left_out else kept


def _sizes(body):
    """{field: bytes} of a body that was too long, so that it can be asked for by some of its fields."""
    return {name: bytes_of(value) for name, value in list(body.items())[:100]}


def part_of(text, begin, most):
    """As much of a text, from this letter on, as takes no more than `most` bytes. One letter at least, so that whoever reads on comes to its end."""
    part = text[begin:begin + max(most, 1)]
    while len(part) > 1 and bytes_of(part) > most:
        part = part[:max(1, len(part) * most // bytes_of(part))]
    return part


def bytes_of(value):
    """How many bytes a value takes in the answer."""
    return len(json.dumps(value, default=str))
