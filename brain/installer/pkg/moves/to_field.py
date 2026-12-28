"""The mover for a renamed field: the values of one field move to its new name, for the records of one Type.

    {"type": "Loan", "field": "note", "to": "remark"}
    to     the field's new name, as the package's new release declares it

Each record is one edit at the revision the dry run saw: the value is set under the new name and the old name is taken out, so a record
changed meanwhile is refused whole and listed. A record whose new field holds another value is left and listed; one already moved needs
nothing. The way back puts each value under its old name again; a record whose new field holds another value since, or whose old one has a
value again, is left as it is and listed. The core's own history holds each body before the edit, for whoever may change the record.

Run it once the release that names the new field is in force, and before an automation or a filing reads the new name. Each record moved is
an edit: an Automation that a change of the Type sets off runs once for each, and one that writes the Type's records and trusts only its
own writes no longer follows a record that the person who ran this wrote last. So every Automation that names the Type has to be named.
"""
import re

from . import batches
from .automations import named_all
from .sent import NOT_KNOWN, of_this
from .records import Records, Unfit, body_of
from .batches import BATCH

MOVE, MAY = {"type", "field", "to"}, {}    # what a move says; what it may leave out, and what that means
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
KIND = re.compile(r"[A-Z][A-Za-z0-9]{0,63}")


def check(move):
    if not (isinstance(move.get("type"), str) and KIND.fullmatch(move["type"])):
        raise Unfit("the Type is a Type's name")
    for word in ("field", "to"):
        if not (isinstance(move.get(word), str) and NAME.fullmatch(move[word])) or move[word] == "kind":
            raise Unfit("%s is a field's name, never kind" % word)
    if move["field"] == move["to"]:
        raise Unfit("the field and its new name are the same")


def look(record, move):
    """what one record needs: {"value"}; {"left": why, "value"}; or None, nothing"""
    body = body_of(record)
    if record.get("ended") or move["field"] not in body:
        return None
    value = body[move["field"]]
    if move["to"] in body and body[move["to"]] != value:
        return {"left": "%s holds another value" % move["to"], "value": value}
    return {"value": value}


def touches(move):
    """what the move and its way back do that may start an Automation (automations.py)"""
    return {"edits": [move["type"]]}


def dry_run(brain, move, named=()):
    """the plan: {"move", "write": [{id, rev, value, both}], "left": [{id, why, value}], "nothing": n, "automations": [name]}. Reads only.
    both: the new name held the same value already. Refused while an Automation that names the Type is not among `named`"""
    check(move)
    automations = named_all(brain, touches(move), named)
    plan = {"move": move, "write": [], "left": [], "nothing": 0, "automations": automations}
    for record in brain.of_kind(move["type"]):
        needs = look(record, move)
        if needs is None:
            plan["nothing"] += 1
        elif "left" in needs:
            plan["left"].append({"id": record["id"], "why": needs["left"], "value": needs["value"]})
        else:
            plan["write"].append({"id": record["id"], "rev": record["rev"], "value": needs["value"], "both": move["to"] in body_of(record)})
    return plan


def ops_of(step, move, body):
    """one record's edit: the value under the new name, the old name out, at the revision read"""
    edit = {"op": "edit", "id": step["id"], "rev": step["rev"], "unset": [move["field"]]}
    return [dict(edit, set={move["to"]: step["value"]}) if move["to"] not in body else edit]


def changed(record, step, move):
    """why a step no longer holds; "already" when the value has moved; None when it holds"""
    if record is None or record.get("ended"):
        return "it has ended or is out of sight since the dry run"
    body = body_of(record)
    if body.get("kind") != move["type"]:
        return "it is no %s" % move["type"]
    if move["field"] not in body and move["to"] in body and body[move["to"]] == step["value"]:
        return "already"
    if record["rev"] != step["rev"] or move["field"] not in body or body[move["field"]] != step["value"]:
        return "changed since the dry run"
    if move["to"] in body and body[move["to"]] != step["value"]:
        return "%s holds another value" % move["to"]
    return None


def whole(step):
    """whether a line of the file has the form of a dry run's"""
    return isinstance(step, dict) and isinstance(step.get("id"), str) and type(step.get("rev")) is int and "value" in step


def write(brain, plan, sent=None, batch=BATCH, watch=None):
    """what the plan lists, as far as it still stands; the answer is batches.write()'s. sent is not asked: the record itself tells what was done"""
    move, lines = batches.opened(plan, MOVE, check)
    return batches.write(brain, lines, whole, lambda record, step: changed(record, step, move),
                       lambda some: [op for step, record in some for op in ops_of(step, move, body_of(record))], batch,
                       watch=watch)


def back(brain, plan, sent, batch=BATCH, watch=None):
    """what write() sent of the plan, undone; the answer is batches.back()'s"""
    move, lines = batches.opened(plan, MOVE, check)

    def undo(record, step):
        body, mine = body_of(record), of_this(sent, step["id"])
        if not mine:
            moved = move["field"] not in body and body.get(move["to"]) == step["value"]
            return [], NOT_KNOWN if mine is None and moved else None
        if move["field"] in body:
            return [], None if body[move["field"]] == step["value"] else "%s has a value again" % move["field"]
        if move["to"] not in body or body[move["to"]] != step["value"]:
            return [], "%s has another value since" % move["to"]
        edit = {"op": "edit", "id": step["id"], "rev": record["rev"], "set": {move["field"]: step["value"]}}
        return [edit if step.get("both") else dict(edit, unset=[move["to"]])], None

    return batches.back(brain, lines, sent, whole, undo, batch, watch=watch)


def records_for(at, move, **pace):
    return Records(at, **pace)

