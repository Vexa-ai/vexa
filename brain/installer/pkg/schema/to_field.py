"""The mover for a renamed field: the values of one field move to its new name, for the records of one Type, the way to_link.py turns
a field into a link.

    python3 -m pkg.schema to-field <Type>.<old> --to <new> --plan <file> [--automations <name>,...]
    python3 -m pkg.schema to-field --write <file>

    --to        the field's new name, as the package's new release declares it
    --plan      where the dry run is kept, a file that is not there yet and not inside a git work tree: each record that would move and
                every record that is left, with why. It holds the values, so only its owner may read it; the screen shows counts and
                record ids. Delete it when done
    --automations  the Automations that name the Type, each named to say it is known what the move does to them (below)
    --write     do what this file lists, and nothing else
    --brain     which brain

It is a dry run until --write. Each record is one edit at the revision the dry run saw: the value is set under the new name and the
old name is taken out, so a record changed meanwhile is refused whole and listed. The write works each record out again just before,
from the brain as it is then: a record whose old value is not what the file says, or whose new field holds another value, is left and
listed; one already moved needs nothing, so a second write writes nothing. It goes in small batches; one record the brain refuses is
listed and holds up no other. An answer that is no refusal (the brain is down, or did not say) stops the run: it says what was
written, what was not, and what is unknown. No record is ended or deleted, no link is made and no grant is touched.

A record is left, and listed, when its new field already holds another value. Only the records that the person who runs this may see
and change are moved: one they cannot see is neither moved nor counted, and keeps its value under the old name. Run it as somebody
who may see and change them all.

What is kept, and who can put it back: the core's own history holds each record's body before the edit, read by a person who may
change the record. Moving the value back is the same move the other way.

Run it once the release that names the new field is in force, and before an automation or a filing reads the new name. Each record
moved is an edit: an Automation that a change of the Type sets off runs once for each, and one that writes the Type's records and
trusts only its own writes no longer follows a record the person who ran this wrote last. So the dry run lists every Automation the
runner sees that names the Type, and goes on only when --automations names each of them; one the runner cannot see is not listed.
"""
import argparse
import json
import os
import re

from pkg import send
from pkg.send import HttpBrain, Refused
from .records import Records
from .to_link import BATCH, Unfit, body_of, read_again, refuse_plan_in_work_tree, report

MOVE = {"type", "field", "to"}              # what a move says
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


def names_kind(value, kind):
    """whether a body names the kind anywhere below its top: a trigger, a step or a condition on that kind"""
    inner = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return any((isinstance(one, dict) and one.get("kind") == kind) or names_kind(one, kind) for one in inner)


def automations_on(brain, kind):
    """the names of the Automations the runner sees that name this Type"""
    return sorted({str(body_of(a).get("name") or a["id"]) for a in brain.of_kind("Automation") if names_kind(body_of(a), kind)})


def dry_run(brain, move, named=()):
    """the plan: {"move", "write": [{id, rev, value}], "left": [{id, why, value}], "nothing": n, "automations": [name]}. Reads only.
    Refused while an Automation that names the Type is not among `named`"""
    check(move)
    automations = automations_on(brain, move["type"])
    unnamed = [name for name in automations if name not in named]
    if unnamed:
        raise Unfit("these Automations name %s: %s. Each record moved is an edit: one a change sets off runs once a record, and one that "
                    "writes the records no longer follows those the runner wrote last. Name each in --automations to go on"
                    % (move["type"], ", ".join(unnamed)))
    plan = {"move": move, "write": [], "left": [], "nothing": 0, "automations": automations}
    for record in brain.of_kind(move["type"]):
        needs = look(record, move)
        if needs is None:
            plan["nothing"] += 1
        elif "left" in needs:
            plan["left"].append({"id": record["id"], "why": needs["left"], "value": needs["value"]})
        else:
            plan["write"].append({"id": record["id"], "rev": record["rev"], "value": needs["value"]})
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


def write(brain, plan, batch=BATCH):
    """what the plan lists, as far as it still stands -> {"written": [id], "already": [id], "left": [{id, why}], and when it stopped
    before the end "stopped": why, "unknown": [id] of the batch that has no answer, "not_written": [id]}"""
    if not isinstance(plan.get("move"), dict) or set(plan["move"]) != MOVE or not isinstance(plan.get("write"), list):
        raise Unfit("this is not the file of a dry run")
    move, steps = plan["move"], plan["write"]
    check(move)
    out = {"written": [], "already": [], "left": [], "stopped": None, "unknown": [], "not_written": []}
    waiting = [step.get("id") if isinstance(step, dict) else None for step in steps]

    def tell(where, step, why=None):
        i = step.get("id") if isinstance(step, dict) else None
        waiting.remove(i)
        out[where].append({"id": i, "why": why} if where == "left" else i)

    def still(some):
        """[(step, its body now)] of the steps that hold for the records as they are now"""
        some = [step for step in some if whole(step) or tell("left", step, "the file's line is not one of a dry run")]
        records, kept = read_again(brain, [step["id"] for step in some]), []
        for step in some:
            why = changed(records.get(step["id"]), step, move)
            if why:
                tell("already", step) if why == "already" else tell("left", step, why)
            else:
                kept.append((step, body_of(records[step["id"]])))
        return kept

    def put(some):
        out["unknown"] = [step["id"] for step, _ in some]
        try:
            results = brain.write([op for step, body in some for op in ops_of(step, move, body)])
        except Refused:
            out["unknown"] = []
            raise
        if any(result.get("replayed") for result in results):           # an answer kept from an earlier write: what it says stood then
            for step, _ in still([step for step, _ in some]):
                tell("left", step, "the brain answered from the receipt of an earlier, equal write and wrote nothing now")
        else:
            for step, _ in some:
                tell("written", step)
        out["unknown"] = []

    try:
        for at in range(0, len(steps), batch):
            some = still(steps[at:at + batch])
            try:
                if some:
                    put(some)
            except Refused:
                for step, _ in some:                    # each alone, so that one holds up no other
                    for one in still([step]):
                        try:
                            put([one])
                        except Refused as refused:
                            tell("left", one[0], "the brain refused it: %s" % refused)
    except (Exception, SystemExit) as error:            # whatever it was, what is done is said
        out["stopped"] = "%s: %s" % (type(error).__name__, error)
        out["unknown"] = [i for i in out["unknown"] if i in waiting]
        out["not_written"] = [i for i in waiting if i not in out["unknown"]]
    return out


def parse(args):
    reader = argparse.ArgumentParser(prog="python3 -m pkg.schema to-field", usage=__doc__, add_help=False)
    reader.add_argument("what", nargs="?")
    for flag in ("--to", "--plan", "--write", "--brain", "--automations"):
        reader.add_argument(flag)
    given = reader.parse_args(args)
    if given.write:
        if given.what or given.plan or given.to or given.automations:
            reader.error("--write takes the file of a dry run and nothing else: the file says what to do")
        return given, None
    kind, _, field = (given.what or "").partition(".")
    if not (kind and field and given.to and given.plan):
        reader.error("name <Type>.<field>, --to and --plan")
    return given, {"type": kind, "field": field, "to": given.to}


def run(args):
    given, move = parse(args)
    at = HttpBrain(given.brain)
    try:
        if move:
            check(move)                                 # before any brain is reached
            if os.path.lexists(given.plan):
                raise Unfit("%s is there already: name a new file for the plan" % given.plan)
            refuse_plan_in_work_tree(given.plan)
            return look_first(at, move, given.plan, [n for n in (given.automations or "").split(",") if n])
        with open(given.write, encoding="utf-8") as f:
            plan = json.load(f)
        if not isinstance(plan, dict) or plan.get("brain") != at.address:
            raise Unfit("%s is not a dry run made on %s" % (given.write, at.address))
        return report(write(Records(at), plan))
    except Unfit as unfit:
        raise SystemExit(str(unfit))


def look_first(at, move, path, named=()):
    plan = dict(dry_run(Records(at), move, named), brain=at.address)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=1)
    for left in plan["left"]:
        send.tell("%s  left: %s" % (left["id"], left["why"]))
    if plan["automations"]:
        send.tell("named, and set off or bypassed by the move: %s" % ", ".join(plan["automations"]))
    send.tell("dry run, nothing written: %d to move, %d left, %d need nothing. The values are in %s" % (
        len(plan["write"]), len(plan["left"]), plan["nothing"], path))
    return 0
