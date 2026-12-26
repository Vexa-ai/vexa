"""The mover: a field that holds another record's id, key or name becomes a link to that record, for the records of one Type.

    python3 -m pkg.schema to-link <Type>.<field> --target <Type> --by id --link <code> --plan <file>
    python3 -m pkg.schema to-link --write <file>

    --target    the Type of the records the field speaks of
    --by        what the field holds: id, or the target's own fields to look the value up in, such as name or domain,email. The whole
                value has to be the same; nothing is guessed from a part of it, from upper and lower case or from a list of other names
    --link      the link's code
    --dir in    the link runs from the target to the record; without it, from the record to the target
    --clear     take the value out of the field as well. Without it the field stays, for the pages and tools that still read it. Never on a
                Type whose records an automation writes, nor on a field that an automation or a filing reads: see the last part below
    --plan      where the dry run is kept, a file that is not there yet and not inside a git work tree: what each record would get, and
                every record that is left with why. It holds the values, so only its owner may read it; the screen shows counts and
                record ids. Delete it when done
    --write     do what this file lists, and nothing else
    --brain     which brain

It is a dry run until --write. The write works each record out again just before, from the brain as it is then, and writes only what
comes out as the file says: a record that is not at the revision the dry run saw, a target that no longer holds the value, or a line
of the file that says something else is left and listed. A link that is there already needs nothing, so a second write writes nothing.
It goes in small batches; one record the brain refuses is listed and holds up no other. An answer that is no refusal (the brain is
down, or did not say) stops the run: it says what was written, what was not, and what is unknown. No record is ended or deleted, and no
grant is touched.

A record is left, and listed, when its value fits no record or several, when what it fits has ended, when it is itself, when a link of
this code already goes to another record of that Type, or when one value of a list cannot be resolved. A value is looked up among the
records that the person who runs this may see: one that is hidden from them is not counted, so run it as somebody who sees them all.

Who sees what. Sight comes only from the core's own links (member, see, change, in), and those are refused here: so is the link that
lands a package. A link of code 100 and up gives nobody a record, and it is shown only to a person who may see both ends. Nothing else is
written: no fact of the mover's own.

What is kept, and who can put it back. The core's own history holds the old value (the edit that --clear makes) and a record of each
link added, on both of its ends. They are read only by a person who may change the record they stand on:
    whoever ran the move           reads in the receipts on their own record each link it made, with both ends
    who may change the record      reads the old value, and that a link of this code and direction was added, not to what. For an end
                                   they may see, the link itself says when it was made: at the very moment of the edit, it is the move's
    who may change both ends       can also join the two halves of a link by their pair number, a link taken out since included
    who may only see the record    reads neither
Without --clear the field stands as it was, and there is no edit to carry the revision: a change in the moment between the last read and
the write is not seen, and the link then comes from the value as it was. With --clear the brain itself refuses that write.

Never --clear on a Type whose records an automation writes, whatever the field: the record was then last written by the person who ran
this, and an automation that trusts only its own writes no longer follows it. Never --clear a field that an automation or a filing
reads: whoever looks for the value finds nothing. The brain does not stop it:
it refuses to lose a required field only where the Type says strict, and takes the edit of any other.

The brain answers the very same write from the receipt of the first and writes nothing. A record that this leaves without its link
(somebody took the link out, and nothing else changed) is listed, not counted as written: make that link by hand.
"""
import argparse
import json
import os
import subprocess

from pkg import send
from pkg.send import HttpBrain, Refused
from .records import BUSY, Records

BATCH = 20                      # records in one write
CODES = range(100, 1000)        # the links that give no sight
MOVE = {"type", "field", "target", "by", "link", "dir", "clear"}        # what a move says
LANDING = 110                   # a package's landing: made by an install only


class Unfit(Exception):
    """the request itself cannot be done"""


def check(move):
    code = move["link"]
    if move["dir"] not in ("out", "in"):
        raise Unfit("--dir is out or in")
    if type(code) is not int or code not in CODES or code == LANDING:
        raise Unfit("link code %s: a field becomes a link of code %d to %d that is not %d. A lower code decides who sees and changes a record"
                    % (code, CODES[0], CODES[-1], LANDING))


def body_of(record):
    body = record.get("body")
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            return {}
    return body if isinstance(body, dict) else {}


class Targets:
    """the records a value may mean, by what the field holds"""

    def __init__(self, records, by):
        self.by, self.ids, self.found = by, {r["id"] for r in records}, {}
        self.ended = {r["id"] for r in records if r.get("ended")}
        for record in records:
            for value in {record["id"]} if by == ["id"] else self.values(record):
                self.found.setdefault(value, set()).add(record["id"])

    def values(self, record):
        body, out = body_of(record), set()
        for field in self.by:
            held = body.get(field)
            out |= {v for v in (held if isinstance(held, list) else [held]) if isinstance(v, str) and v}
        return out

    def one(self, value):
        """(the one record's id, None) or (None, why not)"""
        fits = self.found.get(value, set()) if isinstance(value, str) else set()
        live = sorted(fits - self.ended)
        if len(live) == 1:
            return live[0], None
        if live:
            return None, "fits several: %s" % ", ".join(live)
        return None, "fits an ended one: %s" % ", ".join(sorted(fits)) if fits else "fits none"


def look(record, move, targets):
    """what one record needs: {"value", "to": every end it names, "links": those not linked yet}; {"left": why, "value"}; or None, nothing"""
    value = body_of(record).get(move["field"])
    if record.get("ended") or value in (None, "", []):
        return None
    ends, unfit = [], []
    for one in value if isinstance(value, list) else [value]:
        end, why = targets.one(one)
        if end == record["id"]:
            end, why = None, "names itself"
        if end is None:
            unfit.append(why)
        elif end not in ends:
            ends.append(end)
    if unfit:
        return {"left": "; ".join(unfit), "value": value}
    there = linked(record, move)
    other = sorted((there & targets.ids) - set(ends) - targets.ended)
    if other and not isinstance(value, list):
        return {"left": "already linked to another %s: %s" % (move["target"], ", ".join(other)), "value": value}
    links = [end for end in ends if end not in there]
    return {"value": value, "to": ends, "links": links} if links or move["clear"] else None


def linked(record, move):
    """the ends that the record's links of this code and direction go to"""
    return {l["id"] for l in record.get("links") or () if l.get("kind") == move["link"] and l.get("dir") == move["dir"]}


def dry_run(brain, move):
    """the plan: {"move", "write": [{id, rev, value, to, links}], "left": [{id, why, value}], "nothing": n}. Reads only"""
    check(move)
    targets, plan = Targets(brain.ever_of_kind(move["target"]), move["by"]), {"move": move, "write": [], "left": [], "nothing": 0}
    for record in brain.of_kind(move["type"]):
        needs = look(record, move, targets)
        if needs is None:
            plan["nothing"] += 1
        elif "left" in needs:
            plan["left"].append({"id": record["id"], "why": needs["left"], "value": needs["value"]})
        else:
            plan["write"].append(dict(needs, id=record["id"], rev=record["rev"]))
    return plan


def ops_of(step, move):
    """one record's changes, the edit first: it names the revision, so a record changed meanwhile refuses them all"""
    ops = [{"op": "edit", "id": step["id"], "rev": step["rev"], "unset": [move["field"]]}] if move["clear"] else []
    for end in step["links"]:
        src, dst = (step["id"], end) if move["dir"] == "out" else (end, step["id"])
        ops.append({"op": "link", "src": src, "dst": dst, "kind": move["link"]})
    return ops


def write(brain, plan, batch=BATCH):
    """what the plan lists, as far as it still stands -> {"written": [id], "already": [id], "left": [{id, why}], and when it stopped
    before the end "stopped": why, "unknown": [id] of the batch that has no answer, "not_written": [id]}"""
    if not isinstance(plan.get("move"), dict) or set(plan["move"]) != MOVE or not isinstance(plan.get("write"), list):
        raise Unfit("this is not the file of a dry run")
    move, steps = plan["move"], plan["write"]
    check(move)
    out = {"written": [], "already": [], "left": [], "stopped": None, "unknown": [], "not_written": []}
    waiting = [step.get("id") if isinstance(step, dict) else None for step in steps]        # with no word on them yet

    def tell(where, step, why=None):
        i = step.get("id") if isinstance(step, dict) else None
        waiting.remove(i)
        out[where].append({"id": i, "why": why} if where == "left" else i)

    def still(some):
        """the steps that hold for the records as they are now"""
        some = [step for step in some if whole(step) or tell("left", step, "the file's line is not one of a dry run")]
        records, kept = read_again(brain, [i for step in some for i in [step["id"]] + step["to"]]), []
        for step in some:
            why = changed(records, step, move, targets)
            if why:
                tell("already", step) if why == "already" else tell("left", step, why)
            else:
                kept.append(step)
        return kept

    def put(some):
        """send these steps as one batch"""
        out["unknown"] = [step["id"] for step in some]
        try:
            results = brain.write([op for step in some for op in ops_of(step, move)])
        except Refused:
            out["unknown"] = []
            raise
        if any(result.get("replayed") for result in results):                            # an answer kept from an earlier write: what it says stood then
            for step in still(some):
                tell("left", step, "the brain answered from the receipt of an earlier, equal write and wrote nothing now")
        else:
            for step in some:
                tell("written", step)
        out["unknown"] = []

    try:
        targets = Targets(brain.ever_of_kind(move["target"]), move["by"]) if steps else None
        for at in range(0, len(steps), batch):
            some = still(steps[at:at + batch])
            try:
                if some:
                    put(some)
            except Refused:
                for step in some:                       # each alone, so that one holds up no other
                    for one in still([step]):
                        try:
                            put([one])
                        except Refused as refused:
                            tell("left", one, "the brain was busy with other writes: run the same --write again"
                                 if refused.reason in BUSY else "the brain refused it: %s" % refused)
    except (Exception, SystemExit) as error:            # whatever it was, what is done is said
        out["stopped"] = "%s: %s" % (type(error).__name__, error)
        out["unknown"] = [i for i in out["unknown"] if i in waiting]
        out["not_written"] = [i for i in waiting if i not in out["unknown"]]
    return out


def whole(step):
    """whether a line of the file has the form of a dry run's"""
    texts = lambda value: isinstance(value, list) and all(isinstance(v, str) for v in value)
    return (isinstance(step, dict) and isinstance(step.get("id"), str) and type(step.get("rev")) is int and "value" in step
            and texts(step.get("to")) and texts(step.get("links")))


def changed(records, step, move, targets):
    """why a step no longer holds; "already" when nothing is left to do; None when it holds: worked out again, it is what the file says"""
    record = records.get(step["id"])
    if record is None or record.get("ended"):
        return "it has ended or is out of sight since the dry run"
    body = body_of(record)
    if body.get("kind") != move["type"]:
        return "it is no %s" % move["type"]
    if step["to"] and set(step["to"]) <= linked(record, move) and not (move["clear"] and move["field"] in body):
        return "already"
    if record["rev"] != step["rev"] or body.get(move["field"]) != step["value"]:
        return "changed since the dry run"
    needs = look(record, move, targets) or {"left": "it needs nothing now"}
    if "left" in needs:
        return "since the dry run: %s" % needs["left"]
    if needs["to"] != step["to"]:
        return "the value now means another record than the file says"
    if needs["links"] != step["links"]:
        return "the file's links are not those it needs now"
    near = Targets([records[end] for end in step["to"] if records.get(end)], move["by"])       # as they are at this moment
    for value in step["value"] if isinstance(step["value"], list) else [step["value"]]:
        if near.one(value)[0] is None:
            return "its target has ended, is out of sight or no longer holds the value"
    return None


def read_again(brain, ids):
    """{id: the record as it is now}"""
    brain.refresh(ids)
    return {i: brain.get(i) for i in ids}


def parse(args):
    reader = argparse.ArgumentParser(prog="python3 -m pkg.schema to-link", usage=__doc__, add_help=False)
    reader.add_argument("what", nargs="?")
    for flag in ("--target", "--by", "--plan", "--write", "--brain"):
        reader.add_argument(flag)
    reader.add_argument("--link", type=int)
    reader.add_argument("--dir")
    reader.add_argument("--clear", action="store_true")
    given = reader.parse_args(args)
    if given.write:
        if given.what or given.plan or given.target or given.by or given.link is not None or given.dir or given.clear:
            reader.error("--write takes the file of a dry run and nothing else: the file says what to do")
        return given, None
    kind, _, field = (given.what or "").partition(".")
    if not (kind and field and given.target and given.by and given.link is not None and given.plan):
        reader.error("name <Type>.<field>, --target, --by, --link and --plan")
    return given, {"type": kind, "field": field, "target": given.target, "by": given.by.split(","), "link": given.link,
                   "dir": given.dir or "out", "clear": given.clear}


def run(args):
    given, move = parse(args)
    at = HttpBrain(given.brain)
    try:
        if move:
            check(move)                                 # before any brain is reached
            if os.path.lexists(given.plan):
                raise Unfit("%s is there already: name a new file for the plan" % given.plan)
            refuse_plan_in_work_tree(given.plan)
            return look_first(at, move, given.plan)
        with open(given.write, encoding="utf-8") as f:
            plan = json.load(f)
        if not isinstance(plan, dict) or plan.get("brain") != at.address:
            raise Unfit("%s is not a dry run made on %s" % (given.write, at.address))
        return report(write(Records(at), plan))
    except Unfit as unfit:
        raise SystemExit(str(unfit))


def refuse_plan_in_work_tree(path):
    """A plan holds the values of the records it moves, so it is never written inside a git work tree, where a commit could take it"""
    try:
        inside = subprocess.run(["git", "-C", os.path.dirname(os.path.abspath(path)), "rev-parse", "--is-inside-work-tree"],
                                capture_output=True, text=True).stdout.strip()
    except FileNotFoundError:
        return
    if inside == "true":
        raise Unfit("%s is inside a git work tree: the plan holds the records' values, so keep it outside one" % path)


def look_first(at, move, path):
    plan = dict(dry_run(Records(at), move), brain=at.address)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=1)
    for step in plan["write"]:
        send.tell("%s  -> %s" % (step["id"], ", ".join(step["to"])))
    for left in plan["left"]:
        send.tell("%s  left: %s" % (left["id"], left["why"]))
    send.tell("dry run, nothing written: %d to write, %d left, %d need nothing. The values are in %s" % (
        len(plan["write"]), len(plan["left"]), plan["nothing"], path))
    return 0


def report(done):
    for left in done["left"]:
        send.tell("%s  left: %s" % (left["id"], left["why"]))
    for word, said in (("unknown", "unknown, the brain did not say"), ("not_written", "not written")):
        for i in done[word]:
            send.tell("%s  %s" % (i, said))
    send.tell("written %d, already there %d, left %d" % (len(done["written"]), len(done["already"]), len(done["left"])))
    if done["stopped"]:
        send.tell("stopped before the end, %d unknown and %d not written: %s" % (len(done["unknown"]), len(done["not_written"]), done["stopped"]),
                  "The same --write goes on from what is there")
    return 1 if done["left"] or done["stopped"] else 0
