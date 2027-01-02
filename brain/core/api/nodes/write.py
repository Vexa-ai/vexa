"""Writing. One door for one operation and for many."""

import json
import re

from core.api.language.check_value import DEEPEST
from core.api.nodes import asked, link_kinds, settings
from core.api.nodes.once import answered, hash_of, number_of, once
from core.api.nodes.operations import OPERATIONS, TAKES, There
from core.api.nodes.own_collection import own_of
from core.api.nodes.wrong import refuse_where_it_lies
from core.api.request import time_limit
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

MOST = 1000                                          # operations in one write: it holds its locks until the last of them is done
IDS = ("id", "node", "src", "dst", "within", "group")    # the fields in which `$name` stands for a Node this write made
NUL = re.compile(r"(?<!\\)(\\\\)*\\u0000")          # the sign itself, and not a text that speaks of it
LOCK_MS = 3000                                       # the longest a write waits for the locks of all links, so that there is time left to do it
JOINS = ("leave", "accept", "decline")     # by these somebody comes into a Group or goes out of it


class Made(str):
    """A `$name` as a Step says it, also inside a text: a job names what was asked for, and one write makes both. What a person typed is a plain text, however it looks."""


class Tried(Exception):
    """A trial: all was done and judged, and is taken back. results: what came of it."""

    def __init__(self, results):
        super().__init__()
        self.results = results


def write(caller, ops, request=None, try_only=False, sent=None, first=None, last=None):
    """* All or nothing. The same request twice writes once. Counts against the limits of the Account.

    ops: a list of {op, ...}. sent: what the number of the request stands for, as a hash, when that is more than `ops`.
    first(base) and last(base, results), given by other folders of the API and never by a request, stand in the same write: when one of
    them refuses, nothing is written. They may be called again, so they do nothing outside the database."""
    ops, try_only = _read(ops), asked.yes_or_no(try_only, "try_only")
    request, sent = number_of(request, try_only), sent or hash_of(ops)
    ops = [{**op, "kind": link_kinds.number_of(op["kind"])} if op["op"] in ("link", "unlink") else op for op in ops]
    settings.values(fresh=True), link_kinds.names(fresh=True)    # asked for now: inside the write no second one may be opened
    _count_addresses(caller, ops, request, sent)

    def do(base, turn):
        """The write, from its first line to its last."""
        _lock(base, ops, alone=turn > 0)
        if first:
            first(base)
        results = _do(base, ops)
        refuse_where_it_lies(base, ops, results)
        _count(base, ops, results)
        if last:
            last(base, results)
        if try_only:
            base.execute("SET CONSTRAINTS ALL IMMEDIATE")           # what would be refused at the end is refused in a trial too
            raise Tried(results)
        return results
    try:
        return once(caller, do, request, sent)
    except Tried as tried:
        return {"results": tried.results, "tried": True}
    except There as there:                                          # its name is taken: nothing of this write was done, and that is no fault
        return {"results": [there.answer], "already": True, **({"tried": True} if try_only else {})}


def _read(ops):
    """The operations, each with the fields it takes and no other, before anything is asked."""
    if not isinstance(ops, list) or not 1 <= len(ops) <= MOST:
        raise asked.refuse("ops is a list of 1 to %d operations" % MOST)
    try:
        if NUL.search(json.dumps(ops, allow_nan=False)):
            raise asked.refuse("the character NUL cannot be kept")
    except ValueError:
        raise asked.refuse("NaN and Infinity are no JSON") from None
    return [_read_one(op) for op in ops]


def _read_one(op):
    if not isinstance(op, dict) or not isinstance(op.get("op"), str) or op["op"] not in OPERATIONS:
        raise asked.refuse("op is one of %s" % ", ".join(OPERATIONS))
    if "in" in op and "within" not in op:            # a request says `in`, which Python keeps for itself
        op = {("within" if field == "in" else field): value for field, value in op.items()}
    takes = TAKES[op["op"]]
    asked.only(op, ("op", "as", *takes), op["op"])
    missing = [field for field, must in takes.items() if must and field not in op]
    if missing:
        raise asked.refuse("%s needs %s" % (op["op"], ", ".join(missing)))
    if op.get("as") is not None:
        asked.text(op["as"], "as")
    return op


def _do(base, ops):
    """One after the other -> the answer of each. When there are several, a refusal says which one it was, and so does the answer that a name was taken."""
    made, results = {}, []
    for number, op in enumerate(ops):
        try:
            given = {field: _meant(value, field, made) for field, value in op.items() if field not in ("op", "as")}
            if op["op"] == "make":
                given["filed_in"] = [_meant(at, "dst", made) for at in _files(op, ops)]
            result = OPERATIONS[op["op"]](base, **given)
        except There as there:
            if len(ops) > 1:
                there.answer["op"] = number
            raise
        except Refusal as refusal:
            if len(ops) > 1:
                refusal.more.setdefault("op", number)
            raise
        if op.get("as") is not None:
            made["$" + op["as"].lstrip("$")] = result.get("id")
        results.append(result)
    return results


def _files(make, ops):
    """The Collections into which the same write puts what it makes here. They decide in which Group it stands, so they are there before it."""
    called = make.get("as") and "$" + make["as"].lstrip("$")
    return [op["dst"] for op in ops if called and op["op"] == "link" and op["kind"] == link_kinds.IN and op["src"] == called]


def _meant(value, field, made, deep=0):
    """The id a `$name` stands for; any other value as it is. Inside a text only what is Made is such a name. What lies deeper than that is refused when it is to be kept."""
    if isinstance(value, (dict, list)) and deep <= DEEPEST:
        if isinstance(value, list):
            return [_meant(one, None, made, deep + 1) for one in value]
        return {name: _meant(one, None, made, deep + 1) for name, one in value.items()}
    if not isinstance(value, Made) and (field not in IDS or not isinstance(value, str) or not value.startswith("$")):
        return value
    if value not in made:
        raise asked.refuse("no operation before this one made %s" % value[:100])
    return made[value]


def _lock(base, ops, alone):
    """All locks this write will need, first and in one order, so that no two writes wait for each other. alone: it met another one already."""
    links = [_known({"kind": op["kind"], "src": op["src"], "dst": op["dst"], "ends": op["op"] == "unlink"})
             for op in ops if op["op"] in ("link", "unlink")]
    links += [_known({"kind": link_kinds.SEE, "dst": op.get("group") or op.get("node"), "ends": op["op"] in ("leave", "decline")}) for op in ops if op["op"] in JOINS]
    if not links:
        return
    _where_it_is_filed(base, ops, links)
    left = max(1, int((time_limit.time_left() - 1) * 1000))
    base.execute("SELECT set_config('lock_timeout', %s, true)", ("%dms" % min(LOCK_MS, left),))
    base.execute("SELECT core_lock_first(%s::jsonb, alone => %s)", (json.dumps(links), alone))
    base.execute("SELECT set_config('lock_timeout', %s, true)", ("%dms" % left,))


def _where_it_is_filed(base, ops, links):
    """Of a Collection that each Group has for itself, my Group's own is locked, as it is written to. Else all Groups would wait for each other at the one they share.
    None is made yet: then it is not known, and is locked when it comes. A write in which somebody joins or leaves a Group may still change which one is mine: it locks as sent."""
    if any(op["op"] in JOINS for op in ops):
        return
    own = {}
    for link in links:
        if link["kind"] != link_kinds.IN or "dst" not in link:
            continue
        shared = link.pop("dst")
        try:
            if shared not in own:
                own[shared] = own_of(base, shared)
        except Refusal as refusal:
            if len(ops) > 1:
                refusal.more.setdefault("op", next(number for number, op in enumerate(ops) if op.get("dst") == shared))
            raise
        if own[shared]:
            link["dst"] = own[shared]


def _known(link):
    """Without what is not an id yet: a `$name`, or a field that is wrong and is refused in its turn."""
    def is_id(value):
        try:
            return bool(asked.id_of(value))
        except Refusal:
            return False
    return {field: value for field, value in link.items() if field in ("kind", "ends") or is_id(value)}


def _count_addresses(caller, ops, request, sent):
    """Counted before the write and in one of their own, so also when that write is refused or only tried. Otherwise one address after another could be
    tried for nothing. The same request sent again is not counted again."""
    invites = sum(op["op"] == "invite" for op in ops)
    if not invites:
        return
    with as_caller(caller) as base:
        if request and answered(base, request, sent) is not None:
            return
        base.execute("SELECT core_spend('invites_a_day', %s)", (invites,))


def _count(base, ops, results):
    """What this Account wrote today, and how many Nodes it has made. The database knows who is not counted, and refuses what is past a limit, and the whole write with it."""
    base.execute("SELECT core_spend('account_writes_a_day', %s)", (len(ops),))
    made = sum(op["op"] == "make" and not result.get("already") for op, result in zip(ops, results))
    if made:
        base.execute("SELECT core_spend('account_nodes', %s)", (made,))
