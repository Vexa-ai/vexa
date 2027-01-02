"""What stands at a service behind a Node, and with whose key is it read.

Whoever sees the Node reads that too, with the key of its owner and while they keep that service on.
Who reads behind the Node and who hears a recording, the database says. Here it is found out only what the Node stands for: whose it is, which
service holds its words, and that it is the same Account there. What cannot be found out plainly gives nothing.
"""

import re
from typing import NamedTuple

from core.api.connections import grant
from core.api.connections.described import Connection, Declared, all_declared, by_name, connection_of, declared_for, eyes_of, may
from core.api.nodes import link_kinds, read
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

PLACE = re.compile(r"(/[A-Za-z0-9_]{1,64}){1,4}")
NUMBER = re.compile(r"[1-9][0-9]{0,18}")
MOST_TIED = 50                      # that an Automation tied to one Node to say where its words are, or who somebody is there. With so many nobody can tell which counts
ITS_TEXT = {"pieces": ["body"]}


class Behind(NamedTuple):
    """What to ask, and with whose key. Two that are the same are asked of the service once."""
    node: str
    owner: str
    connection: Connection
    declared: Declared
    inputs: dict            # taken from the fields of the Node, never from who asks
    grant: str
    wake: dict | None       # {"by": the stream that says there is more, "inputs", "line", "finished"}, when the Package declared one


def may_have(caller, node, call) -> Behind:
    """Asked each time anew: before anything is read, while somebody waits, and before it is handed over.
    -> what to ask the service. Refuses: 404, whatever is not plainly allowed; 409 connect_first: the owner has it no longer connected."""
    at = _where_it_is(caller, node, call)
    declared = next((one for one in all_declared() if one.kind == at["kind"] and one.connection == at["body"].get("connection")), None)
    if not declared or at.get("ended"): raise no_words()
    owner = _made_for(caller, declared, [at["id"]]).get(at["id"])
    if not owner: raise no_words()
    fields, wake = declared.reads.get(call) or (declared.files.get(call) or {}).get("bind"), declared.wakes.get(call)
    if not fields: raise no_words()

    connection = by_name(eyes_of(owner), declared.connection)
    recording = (connection.body.get("calls", {}).get(call) or {}).get("answer") == "bytes"
    if not may(caller, "hear" if recording else "see", at["id"]): raise no_words()
    if not declared.service or _user_of(eyes_of(owner), owner, connection.id) != str(at["body"].get(declared.service + "_user")): raise no_words()
    lets = grant.active(owner, declared.connection)
    if lets.automation != declared.automation: raise no_words()
    return Behind(at["id"], owner, connection, declared, _inputs(at["body"], fields), lets.id,
                  wake and {**wake, "inputs": _inputs(at["body"], wake["bind"])})


def list_in(answer, pick):
    """A list in what the service answered. pick: where it stands, such as /segments, or /recordings/0/files."""
    if not isinstance(pick, str) or not PLACE.fullmatch(pick): raise Refusal(400, "invalid", "pick is a path such as /segments.")
    for step in pick.strip("/").split("/"):
        if isinstance(answer, list): answer = answer[int(step)] if step.isdecimal() and int(step) < len(answer) else None
        else: answer = answer.get(step) if isinstance(answer, dict) else None
    if not isinstance(answer, list): raise Refusal(404, "not_found", "There is no list at that place of the answer.")
    return answer


def no_words() -> Refusal: return Refusal(404, "not_found", "There is nothing to read behind this, or not for you.")


def _where_it_is(caller, node, call):
    """The Node itself; or, when another one says where its words are, the one Node that is tied to it so. A link counts when whoever wrote the Node there
    wrote it too, and that Node when the Automation alone ever wrote in it. Two of them are none: nobody here chooses."""
    at = read.get_node(caller, node, ITS_TEXT)
    declared = [one for one in all_declared() if call in one.reads or call in one.files]
    if any(one.kind == at["kind"] for one in declared): return at
    tied = {}
    for one in declared:
        if not one.tied_by: continue
        ids = _tied_by(one.automation, caller, node, one.tied_by, kind=one.kind)
        if len(ids) == MOST_TIED: raise no_words()
        tied |= _made_for(caller, one, ids)
    if len(tied) != 1: raise no_words()
    return read.get_node(caller, tied.popitem()[0], ITS_TEXT)


def _made_for(caller, declared, ids):
    """{id: person} of those of these Nodes that the Automation alone ever wrote, each in the own Group of this person."""
    if not ids: return {}
    with as_caller(caller) as base:
        whose = {row.node: row.person for row in base.execute("SELECT node::text, person::text FROM core_whose_own(%s::uuid[])", (ids,)) if row.person}
    return {id: person for person in {*whose.values()} for id in _written_only_by(declared.automation, person, [id for id in whose if whose[id] == person])}


def _user_of(caller, account, connection):
    """Who this person is in that service: their number there, or None. It stands on a Node in this person's own Group which the Automation of the Package
    wrote when the service said who had come, linked `about` that person. No number and no id is ever worked out from another: what anybody can work out,
    anybody could write. Only the word of the Automation counts, for the Node and for the link: what the person or a stranger wrote is passed over, so it
    can neither bind somebody nor shut them out. Two answers are refused: nobody here chooses between them."""
    declared = declared_for(connection_of(caller, connection).name)
    if not declared or not declared.service: return None
    field = declared.service + "_user"
    ids = _tied_by(declared.automation, caller, account, "about", field=field)
    two = Refusal(409, "refused", "It is not clear who this person is at the service.")
    if len(ids) >= MOST_TIED: raise two
    if not ids: return None
    found = read.get_nodes(caller, ids, {"pieces": ["body"]})
    if found.get("unread"): raise two           # what could not be read may be another answer
    counts = _written_only_by(declared.automation, account, ids)
    numbers = [str(node["body"].get(field)) for node in found["nodes"] if node["id"] in counts and node["body"].get("person") == account]
    numbers = [number for number in numbers if NUMBER.fullmatch(number)]
    if len(numbers) > 1: raise two
    return numbers[0] if numbers else None


def _written_only_by(automation, person, ids) -> set:
    """Those of these Nodes that this Automation made in this person's own Group, and nobody else ever wrote in. Whose word stands there now cannot be read from who wrote last: that may
    have been another field. Of a version that is no longer kept nobody knows who wrote it, so it is as if somebody else had."""
    with as_caller(eyes_of(person)._replace(only_look=False)) as base:      # who wrote a version is shown only to those who may change the Node. It only looks all the same
        return {row.id for row in base.execute("""SELECT v.id::text AS id FROM core_whose_own(%s::uuid[]) o JOIN node v ON v.id = o.node AND o.person = %s WHERE v.rev = (
            SELECT count(*) FROM fact f WHERE f.node = v.id AND f.source = 'core' AND f.body->>'op' IN ('node.create', 'node.edit') AND f.by = %s)""", ([*ids], person, automation))}


def _tied_by(automation, caller, node, link, kind=None, field=None) -> list:
    """The ids of what this Automation tied to that Node by this kind of link, of those the caller sees: MOST_TIED at the most, only of this Kind, only with this field.
    The database is asked for these alone. What others tie there is not counted, for anybody who sees a Node may tie theirs to it, as many as they like."""
    number = link_kinds.number_of(link)
    with as_caller(caller) as base:
        return [row.id for row in base.execute("""SELECT n.id::text AS id FROM link l JOIN node n ON n.id = l.src WHERE l.dst = %s AND l.kind = %s AND l.by = %s
            AND n.ended IS NULL AND n.kind = coalesce(%s, n.kind) AND (%s::text IS NULL OR core_json(n.body)->>%s IS NOT NULL) LIMIT %s""",
            (node, number, automation, kind, field, field, MOST_TIED))]


def _inputs(body, fields):
    """The Node says what is asked for, so nobody reads anything else through it."""
    inputs = {name: body.get(field) for name, field in fields.items()}
    if any(isinstance(value, bool) or not isinstance(value, (int, str)) or value == "" for value in inputs.values()): raise no_words()
    return inputs
