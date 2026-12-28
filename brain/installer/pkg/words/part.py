"""One record of a release: at which key, with which body, filed where, seen and changed by whom."""
import json
import re

from .names import dumps, setup_key, setup_version


BROKER = "@broker"                                 # the running broker's identity, as a holder the install knows


SEEN_BY_ALL = ("all",)                             # a part everyone signed in may see: each part names who sees it, none by default


def seed(key, order, see, change=("@seed:operator:group",), inside=()):
    """how the install writes a part: at which key, in which order, seen by whom, changed by whom, filed in which collections"""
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


def add_to_setup(parts, package, **words):
    """The package's one Setup (setup.json): made by the first that needs it, each word given added to what is there. A word with
    no value adds nothing, so any order of writers comes to the same Setup."""
    setup = json.loads(parts["setup.json"]) if "setup.json" in parts else {
        "kind": "Setup", "name": package.line["name"], "version": setup_version(package)}
    setup.update({word: value for word, value in words.items() if value})
    add(parts, "setup.json", setup, seed(setup_key(package), 35, see=SEEN_BY_ALL))
