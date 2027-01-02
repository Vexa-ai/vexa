"""The Tools that are always there: each only hands over to the door of its name. What they say of themselves stands in always_there.py."""

import base64
import json

from core.api.changes.since import changes_since, next_changes
from core.api.language.check_value import ID
from core.api.nodes import bytes as files
from core.api.nodes import count as counting
from core.api.nodes import find as finding
from core.api.nodes import change_setting, read
from core.api.nodes import settings as set_values
from core.api.nodes import walk as walking
from core.api.nodes import whoami as about_me
from core.api.nodes import write as writing
from core.api.nodes.size import bytes_of, fit, part_of
from core.api.request.outside import outside
from core.api.request.refusal import Refusal
from core.api.tools import session
from core.api.tools.list import tools_for

CHANGES_AT_ONCE = 100       # as many as an agent takes in at once. `more` says that there are others, so nothing is lost by it


def whoami(caller, inputs):
    now = session.now_in(caller)
    return {**about_me.who_am_i(caller), **({"open": now.open, "job": now.job} if caller.session else {})}


def open_one(caller, inputs):
    """In a session it is then the open one, and its Tools come with it."""
    wants, asked = {"bytes": most_bytes()}, _of_an_address(inputs["node"])
    if ID.fullmatch(asked.lower()):
        node = read.get_node(caller, asked, wants)
    else:
        node = read.get_node_by_name(caller, asked, inputs.get("within"), wants)
    if caller.session is None:
        return node
    session.open_node(caller, caller.session, node["id"])
    fitting = [{"name": tool["name"], "text": tool["text"]} for tool in tools_for(caller, node["id"]) if "tool" in tool]
    return {**node, "open": node["id"], "tools": fitting}


def _of_an_address(node):
    """People paste to their agent what stands in their browser: of an address of this Brain, the last id in it. Nothing is fetched."""
    if not node.lower().startswith(("https://", "http://")): return node
    site = outside().settings["panel_origin"] + "/"
    ids = ID.findall(node.lower())
    if node.startswith(site) and ids: return ids[-1]
    raise Refusal(400, "invalid", "This is not the address of a Node in this Brain. Such a one begins with %s, and the id of the Node stands in it." % site)


def open_many(caller, inputs):
    wants = {"pieces": ["body"], "bytes": most_bytes()}
    return read.get_nodes(caller, inputs["nodes"], {**wants, "fields": inputs["fields"]} if "fields" in inputs else wants)


def read_on(caller, inputs):
    """One field that is too long for an answer, part by part. What is no text is read as JSON."""
    field, begin = inputs["field"], inputs.get("from", 0)
    node = read.get_node(caller, inputs["node"], {"pieces": ["body"], "fields": [field]})
    value = node.get("body", {}).get(field)
    if value is None: raise Refusal(404, "not_found", "This Node has no field %s, or it is empty." % field)
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    given = {"id": node["id"], "rev": node["rev"], "field": field, "from": begin, "letters": len(text), "text": "", "next": len(text)}
    given["text"] = part_of(text, begin, most_bytes() - bytes_of(given))
    given["next"] = begin + len(given["text"])
    if given["next"] >= len(text): del given["next"]
    return given


def read_revision(caller, inputs):
    return fit(read.get_text_at(caller, inputs["node"], inputs["rev"]), most_bytes())


def find(caller, inputs):
    return finding.find(caller, bytes=most_bytes(), **{"within" if name == "in" else name: value for name, value in _names_at_a_job(caller, inputs).items()})


def walk(caller, inputs):
    return walking.walk(caller, bytes=most_bytes(), **_names_at_a_job(caller, inputs))


def _names_at_a_job(caller, inputs):
    """At a job a list that asks for no fields gives what each is called: an agent opens what it needs, and is given no more than it asked for."""
    return inputs if "fields" in inputs or not session.at_a_job(caller) else {**inputs, "fields": ["name", "title"]}


def count(caller, inputs):
    return counting.tally(caller, **inputs)


def changes(caller, inputs):
    """With `wait` it is a Waits when there is nothing yet: no thread is held."""
    place, nodes, seconds = inputs.get("after"), inputs.get("nodes"), inputs.get("wait", 0)
    if seconds:
        return next_changes(caller, place, nodes, CHANGES_AT_ONCE, seconds)
    return changes_since(caller, place, nodes, CHANGES_AT_ONCE)


def get_file(caller, inputs):
    """In base64 four letters stand for three bytes. How long it is stands beside it, so one that is too long is not read at all."""
    size = read.get_node(caller, inputs["node"], {"pieces": ["body"], "fields": ["size"]}).get("body", {}).get("size")
    page = files.get_bytes(caller, inputs["node"]) if not isinstance(size, int) or _fits_here(size) else None
    size = len(page.body) if page else size
    if not _fits_here(size):
        raise Refusal(413, "too_big", "The file has %d bytes, too many for an answer here." % size, bytes=size, address="/v1/bytes/%s" % inputs["node"])
    return {"type": page.type, "size": len(page.body), "content": base64.b64encode(page.body).decode()}


def _fits_here(size): return size * 4 // 3 <= most_bytes()


def settings(caller, inputs):
    """One alone is given whole."""
    given = change_setting.read(caller, inputs.get("at"))
    if "key" in inputs:
        return {**given, "settings": [line for line in given["settings"] if line["key"] == inputs["key"]]}
    fits, unread, left = [], [], most_bytes()
    for line in given["settings"]:
        long = len(json.dumps(line, ensure_ascii=False).encode())
        if long > left:
            unread.append(line["key"])
        else:
            fits.append(line)
            left -= long
    return {**given, "settings": fits, **({"unread": unread} if unread else {})}


def write(caller, inputs, request, sent=None, first=None):
    """sent, first: from the page where a person says yes, as in call.py."""
    return writing.write(caller, inputs["ops"], request, inputs.get("try_only", False), sent=sent, first=first)


# `call_tool` is not here: call.py takes out of it the Tool that is meant. `write` and `change_setting` are called there too, with what the yes brings.
READS = {"whoami": whoami, "open": open_one, "open_many": open_many, "read_on": read_on, "read_revision": read_revision, "find": find, "walk": walk, "count": count,
         "changes": changes, "get_file": get_file, "settings": settings}


# ---- the Nodes of an answer are no more than an agent can take

def most_bytes():
    return set_values.value_of("tool_answer_bytes")


def in_size(answer, most):
    """What a Step of a Tool read. Nodes are no longer than this, and what was left out of one is named in it. What a service said is given whole: a part
    of it would be taken for all of it."""
    is_node = isinstance(answer, dict) and ("nodes" in answer or {"id", "rev"} <= set(answer))
    return fit(answer, most) if is_node else answer
