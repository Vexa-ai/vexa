"""How a mover goes over the lines of a dry run's file: in small batches, each worked out again just before, what is done said even when it
stops. Every mover goes this way: each says only when a line still holds, and what it changes.

    write()  sends the lines that hold          -> {"written", "already", "left", "stopped", "unknown", "not_written"}
    back()   undoes the lines that were sent     -> {"undone", "nothing", "left", "stopped", "stays"}

One record that the brain refuses is listed and holds up no other. An answer that is no refusal (the brain is down, late, or did not say)
stops the run, and the same command goes on from there. sent.py says when a write is a new one for the brain and when the same.
"""
import json
import os
import subprocess
import tempfile

from pkg import send
from pkg.send import Refused
from .records import BUSY, Unfit

BATCH = 20                      # records in one write
WATCHED = 5                     # batches between two looks at the Automations
PAUSE, LATE = 1.0, 3.0          # seconds: between two requests, and for one answer
OLD_ANSWER = "the brain answered from the receipt of an earlier, equal write and wrote nothing now"


def write(brain, steps, whole, stands, ops_of, batch=BATCH, before=lambda some: None, landed=lambda some, results: None, watch=None):
    """whole(step): the line has the form of a dry run's. stands(record, step): None when it holds, "already" when nothing is left to do,
    else why not. ops_of([(step, record)]): what one batch sends. before(steps): reads what stands() needs besides the records themselves.
    landed: told the batch and its results. watch(): raises when the run may not go on; asked again every few batches"""
    out = {"written": [], "already": [], "left": [], "stopped": None, "unknown": [], "not_written": []}
    waiting = [id_of(step) for step in steps]                           # with no word on them yet

    def tell(where, step, why=None):
        waiting.remove(id_of(step))
        out[where].append({"id": id_of(step), "why": why} if where == "left" else id_of(step))

    def still(some):
        """[(step, its record now)] of the steps that hold for the records as they are now"""
        some = [step for step in some if whole(step) or tell("left", step, "the file's line is not one of a dry run")]
        before(some)
        records, kept = read_again(brain, [step["id"] for step in some]), []
        for step in some:
            why = stands(records.get(step["id"]), step)
            if why:
                tell("already", step) if why == "already" else tell("left", step, why)
            else:
                kept.append((step, records[step["id"]]))
        return kept

    def put(some):
        ids, ops = [step["id"] for step, _ in some], ops_of(some)
        out["unknown"] = ids
        try:
            results = brain.write(ops)
        except Refused:
            out["unknown"] = []
            raise
        landed(some, results)
        if any(result.get("replayed") for result in results):           # an answer kept from an earlier write: what it says stood then
            for step, _ in still([step for step, _ in some]):
                tell("left", step, OLD_ANSWER)
        else:
            for step, _ in some:
                tell("written", step)
        out["unknown"] = []

    try:
        for at in range(0, len(steps), batch):
            if watch and at and at % (WATCHED * batch) == 0:
                watch()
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
                            tell("left", step, "the brain was busy with other writes: run write again"
                                 if refused.reason in BUSY else "the brain refused it: %s" % refused)
    except (Exception, SystemExit) as error:            # whatever it was, what is done is said
        out["stopped"] = "%s: %s" % (type(error).__name__, error)
        out["unknown"] = [i for i in out["unknown"] if i in waiting]
        out["not_written"] = [i for i in waiting if i not in out["unknown"]]
    return out


def back(brain, steps, sent, whole, undo, batch=BATCH, stays=lambda record, step: {}, watch=None):
    """sent: what sent.py says is this file's (sent.Ours). undo(record, step): the changes that put one live record back, and why
    something of it cannot be put back, or None. With neither there was nothing to undo.
    stays(record, step): {id: what of it no way back takes away}; the record is empty when it is out of sight.
    watch as in write()"""
    steps = [step for step in steps if whole(step) and step["id"] in sent]
    out = {"undone": [], "nothing": [], "left": [], "stopped": None, "stays": {}}

    def needed(some):
        records, ops, ready = read_again(brain, [step["id"] for step in some]), [], []
        for step in some:
            record = records.get(step["id"])
            out["stays"].update(stays(record or {}, step))
            needs, why = ([], "it has ended or is out of sight") if record is None or record.get("ended") else undo(record, step)
            if why and {"id": step["id"], "why": why} not in out["left"]:
                out["left"].append({"id": step["id"], "why": why})
            if needs:
                ops += needs
                ready.append(step)
            elif not why:
                out["nothing"].append(step["id"])
        return ready, ops

    def put(ready, ops):
        if not ops:
            return
        if any(result.get("replayed") for result in brain.write(ops)):
            out["left"] += [{"id": step["id"], "why": OLD_ANSWER} for step in ready]
        else:
            out["undone"] += [step["id"] for step in ready]

    try:
        for at in range(0, len(steps), batch):
            if watch and at and at % (WATCHED * batch) == 0:
                watch()
            ready, ops = needed(steps[at:at + batch])
            try:
                put(ready, ops)
            except Refused:
                for step in ready:                      # each alone, so that one holds up no other
                    try:
                        put(*needed([step]))
                    except Refused as refused:
                        out["left"].append({"id": step["id"], "why": "the brain refused it: %s" % refused})
    except (Exception, SystemExit) as error:            # whatever it was, what is done is said
        out["stopped"] = "%s: %s" % (type(error).__name__, error)
    return out


def read_again(brain, ids):
    """{id: the record as it is now}"""
    brain.refresh(ids)
    return {i: brain.get(i) for i in ids}


def id_of(step):
    return step.get("id") if isinstance(step, dict) else None


def opened(plan, words, check):
    """(the move, its lines) of a dry run's file; words: what this mover's move says"""
    if not isinstance(plan.get("move"), dict) or set(plan["move"]) != set(words) or not isinstance(plan.get("write"), list):
        raise Unfit("this is not the file of a dry run")
    check(plan["move"])
    return plan["move"], plan["write"]


def kept(path, address):
    with open(path, encoding="utf-8") as f:
        plan = json.load(f)
    if not isinstance(plan, dict) or plan.get("brain") != address:
        raise Unfit("%s is not a dry run made on %s" % (path, address))
    return plan


def refuse_another(plan, path, me):
    """Only who made a dry run goes on with it: somebody else sees other records, and to them a link would look gone, or a match the only one"""
    if plan.get("by") != me:
        raise Unfit("%s was not made by the person who is signed in now: sign in as who made it, or make a new dry run" % path)


def refuse_plan_in_work_tree(path):
    """A plan holds the values of the records it moves, so it is never written inside a git work tree, where a commit could take it"""
    folder = os.path.dirname(os.path.abspath(path))
    while not os.path.isdir(folder):                    # a folder not made yet is judged by the nearest one that is
        folder = os.path.dirname(folder)
    try:
        inside = subprocess.run(["git", "-C", folder, "rev-parse", "--is-inside-work-tree"],
                                capture_output=True, text=True).stdout.strip()
    except FileNotFoundError:
        return
    if inside == "true":
        raise Unfit("%s is inside a git work tree: the plan holds the records' values, so keep it outside one" % path)


def keep(plan, path):
    """the plan on the disk, whole or not at all, for its owner alone; it takes the place of no other file"""
    handle, part = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".part", dir=os.path.dirname(os.path.abspath(path)))
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            json.dump(plan, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.link(part, path)                             # the name is given only now, and never when it is taken
    except FileExistsError:
        raise Unfit("%s is there already: name a new file for the plan" % path)
    finally:
        os.unlink(part)


def report_back(done):
    for left in done["left"]:
        send.tell("%s  left: %s" % (left["id"], left["why"]))
    for i, what in done["stays"].items():
        send.tell("%s  stays: %s" % (i, what))
    send.tell("undone %d, nothing to undo %d, left %d" % (len(done["undone"]), len(done["nothing"]), len(done["left"])))
    if done["stays"]:
        send.tell("stays %d: no fact is taken back and no record is ended here" % len(done["stays"]))
    if done["stopped"]:
        send.tell("stopped before the end: %s" % done["stopped"], "The same command goes on from what is there")
    return 1 if done["left"] or done["stopped"] else 0


def report(done):
    for left in done["left"]:
        send.tell("%s  left: %s" % (left["id"], left["why"]))
    for word, said in (("unknown", "unknown, the brain did not say"), ("not_written", "not written")):
        for i in done[word]:
            send.tell("%s  %s" % (i, said))
    send.tell("written %d, already there %d, left %d" % (len(done["written"]), len(done["already"]), len(done["left"])))
    if done["stopped"]:
        send.tell("stopped before the end, %d unknown and %d not written: %s" % (len(done["unknown"]), len(done["not_written"]), done["stopped"]),
                  "The same command goes on from what is there")
    return 1 if done["left"] or done["stopped"] else 0
