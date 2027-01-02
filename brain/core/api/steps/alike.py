"""Before something is made: is it there already, or something so like it that somebody should look first?

One that is surely the same is the answer, and nothing is made. What only looks alike is a question to whoever calls, who takes one of these or says that it is
none of them. Only what the caller sees is looked at and told: a double that lies where they see nothing stays one. Two calls at the same moment with names
that are alike and not the same are both done.
"""

from core.api.language import value
from core.api.nodes import read, walk
from core.api.nodes.operations import There
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

MOST_NAMESAKES = 20     # of the very same name: which of them is meant is asked of each
NEAREST = 20            # of the others: some of them may be known to be none of them
TOLD = 5                # of all that may be it: a choice among more is none
MOST_TIED = 20          # Nodes one may have in common with the new one and still be asked about at once
QUESTION = "Nothing was made: something like it is there. Take one of these, or say that it is none of them."


def look(said, body, so_far, who):
    """* said: what the Step says in `unless_like`. Raises There with the one it is, or 409 `alike` with the nearest; gives nothing when it is new."""
    caller, none_of = who["caller"], _ids(value.value_of(said.get("but"), so_far))
    for field in said.get("same", ()):
        if _filled(body.get(field)):
            found = [id for id in _of_one_value(caller, body["kind"], field, body[field]) if id not in none_of]
            if len(found) == 1: raise There({**_told(caller, found, said)[0], "already": True})
            if found: raise _question(_told(caller, found[:TOLD], said))
    rows = [row for row in _of_like_names(caller, body) if row.id not in none_of]
    if not rows: return
    very = _told(caller, [row.id for row in rows if row.same][:MOST_NAMESAKES], said)
    surely = [one for one in very if not _differs(one, body, said) and _is_tied(one, said, so_far)]
    if len(surely) == 1: raise There({**surely[0], "already": True})
    others = [row.id for row in rows if not row.same][:max(0, TOLD - len(very))]
    raise _question(very[:TOLD] + _told(caller, others, said))


def _of_one_value(caller, kind, field, value_):
    with as_caller(caller) as base: return [str(id) for (id,) in base.execute("SELECT id FROM core_same(%s, %s, %s)", (kind, field, value_))]


def _of_like_names(caller, body):
    """The nearest first: id, and is it the very name."""
    if not _filled(body.get("name")): return []
    with as_caller(caller) as base:
        rows = base.execute("SELECT id, same FROM core_like(%s, %s, %s)", (body["kind"], body["name"], NEAREST))
        return [row._replace(id=str(row.id)) for row in rows]


def _told(caller, ids, said):
    """{id, rev, body: its name and the fields that were compared, tied?: what it is tied to by the link that is said, by id and name}"""
    if not ids: return []
    fields = sorted({"name", "also", *said.get("same", ())})
    nodes = [{"id": one["id"], "rev": one["rev"], "body": one["body"]} for one in read.get_nodes(caller, ids, {"pieces": ["body"], "fields": fields})["nodes"]]
    if "tied" in said:
        for one in nodes:
            ends = walk.walk(caller, one["id"], said["tied"]["link"], fields=["name"], most=MOST_TIED)["nodes"]
            one["tied"] = [{"id": end["id"], "name": end["body"].get("name")} for end in ends]
    return nodes


def _differs(one, body, said):
    """Two addresses are two people, though they have one name."""
    return any(_filled(body.get(field)) and _filled(one["body"].get(field)) and body[field].lower() != one["body"][field].lower() for field in said.get("same", ()))


def _is_tied(one, said, so_far):
    if "tied" not in said: return True
    to = value.value_of(said["tied"]["to"], so_far)
    return isinstance(to, str) and to.lower() in [end["id"] for end in one["tied"]]


def _question(nodes): return Refusal(409, "alike", QUESTION, alike=nodes)


def _filled(said): return isinstance(said, str) and said.strip() != ""


def _ids(said): return {one.lower() for one in said if isinstance(one, str)} if isinstance(said, list) else set()
