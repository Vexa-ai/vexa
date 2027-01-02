"""A Node as it is given, the same whichever door read it, and where a page of them ended."""

import json
from typing import Any, NamedTuple

from core.api.keys.encrypted import decrypt_for, encrypt_for
from core.api.nodes import link_kinds, settings
from core.api.nodes.size import bytes_of
from core.api.request.refusal import no_right
from core.api.request.room import for_answer
from core.api.request.transaction import as_caller

NOT_FOUND = "There is no such Node, or not for you to see."   # one sentence for both: they are never told apart
READ_AT_FIRST = 250_000                                         # bytes read for an answer without a wait: few are longer
READ_AT_LEAST = 1_000_000                                       # and for one that is longer, however short it is to be: as long as one text may be
PLACE_HOLDS_SECONDS = 24 * 3600                                 # whoever left a list open overnight goes on in it


class Line(NamedTuple):
    """One line of core_read_nodes, its columns in their order. The last four are None unless they were asked for; all but the id, when it was not read any more."""
    id: str
    kind: str
    rev: int
    owner: str
    by: str
    at: Any
    ended: Any
    may_change: bool
    may_share: bool
    inside_only: bool
    bytes: int
    by_keeper: bool
    stands_in: str | None
    body: str | None
    facts: dict | None
    links: dict | None
    rights: dict | None


READ = """SELECT id, kind, rev, owner, by, at, ended, may_change, may_share, inside_only, bytes, by_keeper, stands_in, body, facts, links, rights
  FROM core_read_nodes(%s::uuid[], %s::jsonb)"""


def read_lines(base, ids, wants):
    """{id: Line} for those the caller sees. `wants` is what the database is asked for, beside what every Node has. However many they are: the
    database takes only so many in one question. Whoever reads more than one has asked for the Settings before this reading began."""
    return {row.id: row for some in _in_questions(ids) for row in _read(base, some, wants)}


def read_for_answer(base, ids, wants, most=READ_AT_FIRST):
    """-> ({id: Line}, the ids of those that are there and were not read any more). The same, but no more than so many bytes: thousands of long Nodes are not
    read only to be cut off. Where some are left, `read_longer` reads them all anew."""
    lines, left, room = {}, [], most
    for some in _in_questions(ids):
        # with no room left it is only asked which of them are there: one that is not must not be named as one to ask for again
        for line in _read(base, some, {**wants, "bytes": room} if room > 0 else {}):
            if room <= 0 or line.rev is None: left.append(line.id)
            else: lines[line.id] = line
        room = 0 if left else room - sum(_bytes_read(lines[id]) for id in some if id in lines)
    return lines, left


def read_longer(caller, ids, wants, longest):
    """The same for an answer of `longest` bytes, when more is there than is read at first. It waits until there is room in memory, so no connection is held
    meanwhile. What is too long to stand in an answer takes no room in it, so for a short one more is read than fits: size.fit chooses."""
    most = max(longest, READ_AT_LEAST)
    for_answer(most)
    with as_caller(caller) as base: return read_for_answer(base, ids, wants, most)


def _in_questions(ids):
    at_once = settings.values()["read_nodes_most"] if len(ids) > 1 else 1
    return [ids[start:start + at_once] for start in range(0, len(ids), at_once)]


def _read(base, ids, wants): return [Line(*row) for row in base.execute(READ, (ids, json.dumps(wants)))]


def _bytes_read(line): return len((line.body or "").encode()) + sum(bytes_of(piece) for piece in (line.facts, line.links, line.rights) if piece is not None)


def must_see(base, node):
    """Refuses when the caller does not see this Node."""
    if not base.execute("SELECT id FROM core_access(ARRAY[%s]::uuid[])", (node,)):
        raise not_there(base, node)


def not_there(base, node):
    """The refusal for a Node the caller does not see. Whose Right to it ended reads when; anybody else reads nothing of it."""
    return no_right(base, node, 404, "not_found", NOT_FOUND)


def refuse_not_there(caller, node):
    """The same for a door whose write is over by now: only for this is one more opened."""
    with as_caller(caller) as base:
        raise not_there(base, node)


def node_from(caller, line, questions=None):
    """The Node of nodes/README.md. questions: {piece: its question}, by which a place is encrypted."""
    node = {"id": line.id, "kind": line.kind, "rev": line.rev, "owner": line.owner, "by": line.by, "at": line.at.isoformat(),
            "may_change": line.may_change, "may_share": line.may_share, "trusted": line.by_keeper}
    if line.inside_only:
        node["inside_only"] = True
    if line.stands_in is not None:
        node["stands_in"] = line.stands_in
    if line.ended:
        node["ended"] = line.ended.isoformat()
    if line.body is not None:
        node["body"] = json.loads(line.body)
    if line.facts is not None:
        node["facts"] = line.facts["lines"]
    if line.links is not None:
        node["links"] = [named(link) for link in line.links["lines"]]
    if line.rights is not None:
        node["rights"] = [named(right) for right in line.rights["lines"]]
    following = {piece: encrypt_place(caller, [str(line.id), question], getattr(line, piece)["place"])
                 for piece, question in (questions or {}).items() if getattr(line, piece) is not None}
    following = {piece: after for piece, after in following.items() if after is not None}
    return {**node, "next": following} if following else node


def named(line):
    """A link or a Right with the name of its kind, and without what is not there. That a Right has no holder is said: it was sent to an address, and whose that is, is not told."""
    kept = {field: value for field, value in line.items() if value is not None and value is not False or field in ("readable", "holder")}
    return {**kept, "kind": link_kinds.names().get(line["kind"], str(line["kind"]))}


# ---- where a page of an answer ended

def encrypt_place(caller, question, place):
    """What the caller gives back as `after`; None when that was all. It holds for this caller and this question alone."""
    if place is None:
        return None
    return encrypt_for(_whose(caller, question), "place", {"place": place}, PLACE_HOLDS_SECONDS)


def decrypt_place(caller, question, after):
    """The place in it, as the database gave it. None: from the beginning."""
    if after is None:
        return None
    return decrypt_for(_whose(caller, question), "place", after)["place"]


def _whose(caller, question): return [caller.account, caller.group, caller.acts_for, question]
