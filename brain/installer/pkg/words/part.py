"""One record of a release: at which key, with which body, filed where, seen and changed by whom."""
import re

from .names import dumps


BROKER = "@broker"                                 # the running broker's identity, as a holder the install knows


def seed(key, order, see=("all",), change=("@seed:operator:group",), inside=()):
    """how the install writes a part: at which key, in which order, with which grants, filed in which collections"""
    out = {"key": key, "order": order, "change": list(change), "see": list(see)}
    if inside:
        out["in"] = list(inside)
    return out


def add(parts, path, body, part_seed=None):
    parts[path] = dumps(body)
    if part_seed:
        parts[path + ".seed.json"] = dumps(part_seed)


def named_in(value):
    """the records a declared value names: each @seed:<key> or @identity:<anchor> in it, at any depth (keys of objects too)"""
    found = []
    if isinstance(value, dict):
        for k, v in value.items():
            found += named_in(k) + named_in(v)
    elif isinstance(value, list):
        for v in value:
            found += named_in(v)
    elif isinstance(value, str):
        found += [m.group(0) for m in re.finditer(r"@(?:seed|identity):[A-Za-z0-9_:/.\-]*[A-Za-z0-9_]", value)]
    return found
