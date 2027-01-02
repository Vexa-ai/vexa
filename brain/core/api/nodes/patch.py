"""Changing some fields of a text, or some words in it. What was not named stays as it was."""

import json

from core.api.nodes.asked import refuse
from core.api.request.refusal import Refusal

MOST = 200                  # passages in one change: with more, the whole text is the shorter way to say it


def patched(text, change):
    """* The body with the change in it; the very text that was given when nothing is another by it.

    change: `fields` {name: value} and `without` [name] are whole fields of the body. `places` is a list of {path, old, new}, done in this order: in the
    text at `path`, names and numbers, `old` stands exactly once and `new` comes in its place."""
    fields, without, places = change.get("fields") or {}, change.get("without") or [], change.get("places") or []
    if not isinstance(fields, dict) or not isinstance(without, list) or not all(isinstance(name, str) for name in without):
        raise refuse("fields is an object, and without a list of names")
    if "kind" in fields or "kind" in without:
        raise refuse("the Kind of a Node stays what it is")
    if not isinstance(places, list) or len(places) > MOST or not all(_right_form(place) for place in places):
        raise refuse("places is a list of at most %d of {path, old, new}: path begins with a name that is not kind, and old is not empty" % MOST)
    body = json.loads(text)
    before = json.dumps(body)
    for place in places:
        replace(body, place)
    body.update(fields)
    for name in without:
        body.pop(name, None)
    return text if json.dumps(body) == before else body


def _right_form(place):
    if not isinstance(place, dict) or set(place) != {"path", "old", "new"}:
        return False
    path, old, new = place["path"], place["old"], place["new"]
    return isinstance(old, str) and old != "" and isinstance(new, str) and isinstance(path, list) and bool(path) and isinstance(path[0], str) \
        and path[0] != "kind" and all(isinstance(step, str) or type(step) is int and step >= 0 for step in path)


def replace(body, place):
    """* One passage, in the body itself."""
    *way, last = place["path"]
    try:
        for step in way:
            body = body[step]
        said = body[last]
    except (LookupError, TypeError):
        said = None
    times = said.count(place["old"]) if isinstance(said, str) and isinstance(body, (dict, list)) else 0
    if times != 1:
        raise Refusal(409, "not_there", "%s has these words %d times, and not once." % (".".join(map(str, place["path"])), times), path=place["path"])
    body[last] = said.replace(place["old"], place["new"])
