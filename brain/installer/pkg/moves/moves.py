"""All the moves of one Type's records, from one plan file: what is done, in which order, and what stays where it is and why.

    python3 -m pkg.moves moves <plan file> look  --at <folder>
    python3 -m pkg.moves moves <plan file> left  --at <folder>
    python3 -m pkg.moves moves <plan file> write --at <folder> [--first <n>]
    python3 -m pkg.moves moves <plan file> check --at <folder>
    python3 -m pkg.moves moves <plan file> back  --at <folder>

    look        the dry run of every step, each kept as <folder>/<step>.json, with the counts on the screen. Writes nothing to the brain
    left        the values with no sure match, one a line, into <folder>/left.txt; the screen shows how many and why. Its first line says
                what no list of matches by name can show: a record of the same name that is hidden from the person who runs this
    write       do what the looks list, step by step, and stop at the first step that stops
    check       look again: how much is still to write, and whether each old field is held by as many records as before. Writes nothing
    back        undo what write sent, the last step first, a step that was named by --only too. The links go; each fact and each record that
                write made stays and is named, for no fact is taken back and no record is ended here
    --at        a folder for the files of this run, not inside a git work tree. They hold values: only their owner may read them
    --only      these steps alone, by name, with a comma between
    --first     the first n lines of each step alone, to look at them in the brain before the rest
    --automations  every Automation that a step or its way back sets off or bypasses, by name: look, write and back do nothing until each
                is named, and look says which step sets off which. write and back look again before each step and every few batches
    --pause     seconds between two requests to the brain; 1 when not given
    --late      seconds one answer may take; 3 when not given. A later one is the last: the run stops and says what is left
    --brain     which brain

A plan file belongs to the package whose Type it is of, and lies with it:

    {"type": "Shop",
     "steps": [{"name": "town", "verb": "to-link", "move": {"type": "Shop", "field": "town", "target": "Town", "by": ["name"], "link": 181}}],
     "stays": {"stage": "no page shows it"}}

A step's verb is to-link, to-field, to-fact or to-record; to_link.py, to_field.py, to_fact.py and to_record.py say what its move holds, what
it leaves and what its way back does. Every old value stands in its field while this runs and after it; only to-field takes it to the
field's new name. A step that waits for something says so ("waits_for") and is passed over until --only names it.

Every command may be given again. look keeps the files that are there and goes on with those that are not; name a new folder for a fresh
look. write and back pass over what is done; after a back, write does it all again, but for a renamed field, which needs a fresh look. Only
the person who made the look goes on with it, and only the records that they may see and change are moved or counted.
"""
import argparse
from collections import Counter
import json
import os
import re

from pkg import send
from pkg.send import HttpBrain, NoAnswer
from . import batches as steps, to_fact, to_field, to_link, to_record
from .automations import touched
from .sent import Sent, alone, start
from .records import Records, Unfit, body_of
from .batches import LATE, PAUSE, refuse_plan_in_work_tree, report, report_back

VERBS = {"to-link": to_link, "to-field": to_field, "to-fact": to_fact, "to-record": to_record}
DO = ("look", "left", "write", "check", "back")
STEP = re.compile(r"[a-z][a-z0-9-]{0,40}")


def read(path):
    """the plan file: {"type", "steps": [{name, move, mover, waits_for}], "stays": {field: why}}, or refused whole"""
    with open(path, encoding="utf-8") as f:
        said = json.load(f)
    if not isinstance(said, dict) or set(said) != {"type", "steps", "stays"} or not isinstance(said["steps"], list) or not isinstance(said["stays"], dict):
        raise Unfit("%s is not a plan file: it says type, steps and stays" % path)
    out, names = [], set()
    for step in said["steps"]:
        if not isinstance(step, dict) or not {"name", "verb", "move"} <= set(step) <= {"name", "verb", "move", "waits_for"} or not isinstance(step["move"], dict):
            raise Unfit("a step says name, verb and move, and waits_for when it waits")
        if not STEP.fullmatch(str(step["name"])) or step["name"] in names or step["name"] == "held" or step["verb"] not in VERBS:
            raise Unfit("a step has a name of its own and a verb: %s" % ", ".join(sorted(VERBS)))
        names.add(step["name"])
        mover = VERBS[step["verb"]]
        move = {**mover.MAY, **step["move"]}
        if set(move) != mover.MOVE:
            raise Unfit("%s: a move of %s says %s" % (step["name"], step["verb"], ", ".join(sorted(mover.MOVE))))
        mover.check(move)
        out.append({"name": step["name"], "mover": mover, "move": move, "waits_for": step.get("waits_for")})
    return {"type": said["type"], "steps": out, "stays": said["stays"]}


def chosen(plan, only, done=lambda step: False):
    """the steps to do now; the others that wait are named on the screen. done(step): it was written already, so it waits no more"""
    names = [step["name"] for step in plan["steps"]]
    if only:
        unknown = sorted(set(only) - set(names))
        if unknown:
            raise Unfit("no such step: %s; there are %s" % (", ".join(unknown), ", ".join(names)))
        return [step for step in plan["steps"] if step["name"] in only]
    for step in plan["steps"]:
        if step["waits_for"] and not done(step):
            send.tell("%s: passed over, it waits for %s" % (step["name"], step["waits_for"]))
    return [step for step in plan["steps"] if not step["waits_for"] or done(step)]


def records_for(at, step, pace):
    return step["mover"].records_for(at, step["move"], **pace)


def held(at, plan, pace):
    """{"<Type>.<field>": how many live records hold it}, for every field that keeps its value"""
    fields = {}
    for step in plan["steps"]:
        if step["mover"] is not to_field:               # its old field is empty afterwards, as it should be
            fields.setdefault(step["move"]["type"], set()).update([step["move"]["field"], *(step["move"].get("with") or {}).values()])
    fields.setdefault(plan["type"], set()).update(plan["stays"])
    count = Counter({"%s.%s" % (kind, field): 0 for kind in fields for field in fields[kind]})
    for kind in sorted(fields):
        for record in Records(at, **pace).of_kind(kind):
            body = body_of(record)
            count.update("%s.%s" % (kind, field) for field in fields[kind] if not to_fact.empty(body.get(field)))
    return dict(count)


def guard(at, some, pace, named):
    """refused before the first step, for all steps at once, while an Automation that one of them sets off is not named.
    named: {step's name: the names given for it}"""
    there, unnamed = Records(at, **pace).of_kind("Automation"), []
    for step in some:
        names = [name for name in touched(there, step["mover"].touches(step["move"])) if name not in named[step["name"]]]
        if names:
            unnamed.append("%s: %s" % (step["name"], ", ".join(names)))
    if unnamed:
        raise Unfit("these Automations are set off or bypassed by a step or its way back. Name each in --automations to go on\n%s" % "\n".join(unnamed))


def look(at, plan, some, folder, pace, me, named=()):
    guard(at, some, pace, {step["name"]: named for step in some})
    path = os.path.join(folder, "held.json")
    if not os.path.lexists(path):
        steps.keep({"brain": at.address, "by": me, "held": held(at, plan, pace)}, path)
    counts = steps.kept(path, at.address)["held"]
    for step in some:
        path = place(folder, step)
        if not os.path.lexists(path) and not begun(folder, step):
            steps.keep(dict(step["mover"].dry_run(records_for(at, step, pace), step["move"], named), brain=at.address, by=me), path)
        found = looked(at, step, folder)
        send.tell("%s: %d to write, %d left, %d need nothing" % (step["name"], len(found["write"]), len(found["left"]), found["nothing"]))
        for why, n in reasons(found["left"]):
            send.tell("    left, %s: %d" % (why, n))
    if any(step["mover"] in (to_link, to_record) for step in some):
        send.tell(to_link.UNSEEN)
    for field, why in plan["stays"].items():
        send.tell("%s stays, held by %d: %s" % (field, counts.get("%s.%s" % (plan["type"], field), 0), why))
    return 0


def left(at, plan, some, folder, pace):
    lines = []
    for step in some:
        found = looked(at, step, folder)["left"]
        lines += ["%s\t%s\t%s\t%s\n" % (step["name"], one["id"], one["why"], json.dumps(one["value"], ensure_ascii=False)) for one in found]
        send.tell("%s: %d left" % (step["name"], len(found)))
    path = os.path.join(folder, "left.txt")
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.writelines(["# %s\n" % to_link.UNSEEN, *sorted(lines)])
    send.tell("the values are in %s" % path)
    return 0


def write(at, plan, some, folder, pace, named=(), first=None):
    ready, code = [(step, looked(at, step, folder)) for step in some], 0           # every file is there before the first write
    names = {step["name"]: [*named, *(found.get("automations") or [])] for step, found in ready}
    guard(at, some, pace, names)
    for step, found in ready:
        path = place(folder, step)
        send.tell("%s:" % step["name"])
        watch = lambda step=step: guard(at, [step], pace, names)
        watch()                                         # one may have come while the steps before went
        records, sent = start(records_for(at, step, pace), path, "write")
        done = step["mover"].write(records, dict(found, write=found["write"][:first]), sent, watch=watch)
        code = max(code, report(done))
        if done["stopped"]:
            return 1
    return code


def back(at, plan, some, folder, pace, named=()):
    code, ready = 0, {step["name"]: looked(at, step, folder) for step in some if begun(folder, step)}
    for name in ready:
        Sent(os.path.join(folder, name + ".json")).refuse_lost()
    names = {name: [*named, *(found.get("automations") or [])] for name, found in ready.items()}
    guard(at, [step for step in some if step["name"] in ready], pace, names)      # every file is there before the first is undone
    for step in reversed(some):
        path = place(folder, step)
        if step["name"] not in ready:
            send.tell("%s: nothing was written from here" % step["name"])
            continue
        send.tell("%s:" % step["name"])
        watch = lambda step=step: guard(at, [step], pace, names)
        watch()
        records, sent = start(records_for(at, step, pace), path, "back")
        done = step["mover"].back(records, ready[step["name"]], sent, watch=watch)
        code = max(code, report_back(done))
        if done["stopped"]:
            return 1
    for step in plan["steps"]:
        if step not in some and begun(folder, step):
            send.tell("%s: written from here too, and not undone now" % step["name"])
    return code


def check(at, plan, some, folder, pace):
    """whether nothing is left to write and no old value has gone"""
    code = 0
    for step in some:
        now = step["mover"].dry_run(records_for(at, step, pace), step["move"], None)    # lists what it sets off, and writes nothing
        send.tell("%s: %d still to write, %d left, %d need nothing" % (step["name"], len(now["write"]), len(now["left"]), now["nothing"]))
        code = code or int(bool(now["write"]))
    if not os.path.exists(os.path.join(folder, "held.json")):
        raise Unfit("nothing was looked at in %s yet: run look first" % folder)
    before, now = steps.kept(os.path.join(folder, "held.json"), at.address)["held"], held(at, plan, pace)
    for field in sorted(before):
        if before[field] != now.get(field, 0):
            send.tell("%s: held by %d records at the look, by %d now" % (field, before[field], now.get(field, 0)))
            code = 1
    if code == 0:
        send.tell("nothing is left to write, and every old field is held by as many records as at the look")
    return code


def reasons(found):
    return Counter(one["why"].split(":")[0] for one in found).most_common()


def place(folder, step):
    return os.path.join(folder, step["name"] + ".json")


def begun(folder, step):
    """whether a write of this step began here: one of the two files that say so is enough"""
    return any(os.path.lexists(place(folder, step) + end) for end in (".sent", ".tries"))


def looked(at, step, folder):
    """the kept dry run of a step, only when it is of the very move that the plan file says"""
    path = place(folder, step)
    if not os.path.lexists(path):
        if begun(folder, step):
            raise Unfit("%s is lost, and a write of it began here: what it held is not known" % path)
        raise Unfit("%s was not looked at yet: run look first" % step["name"])
    found = steps.kept(path, at.address)
    if found.get("move") != step["move"]:
        raise Unfit("%s says another move than the plan file: look again in a new folder" % path)
    return found


def parse(args):
    reader = argparse.ArgumentParser(prog="python3 -m pkg.moves moves", usage=__doc__, add_help=False)
    reader.add_argument("plan")
    reader.add_argument("do", choices=DO)
    reader.add_argument("--at", required=True)
    reader.add_argument("--only")
    reader.add_argument("--first", type=int)
    reader.add_argument("--brain")
    reader.add_argument("--automations")
    reader.add_argument("--pause", type=float, default=PAUSE)
    reader.add_argument("--late", type=float, default=LATE)
    given = reader.parse_args(args)
    if given.pause < 0 or given.late <= 0:
        reader.error("--pause is 0 or more, --late more than 0")
    if given.first is not None and (given.do != "write" or given.first < 1):
        reader.error("--first is for write, and 1 or more")
    return given


def run(args):
    given = parse(args)
    try:
        plan = read(given.plan)                         # before any brain is reached
        some = chosen(plan, [name for name in (given.only or "").split(",") if name], lambda step: given.do == "back" and begun(given.at, step))
        refuse_plan_in_work_tree(os.path.join(given.at, "held.json"))
        os.makedirs(given.at, mode=0o700, exist_ok=True)
        at, pace = HttpBrain(given.brain), {"pause": given.pause, "late": given.late}
        more = {"named": [name for name in (given.automations or "").split(",") if name]} if given.do in ("look", "write", "back") else {}
        more.update({"first": given.first} if given.do == "write" else {})
        with alone(given.at):
            me = Records(at, **pace).me()
            for path in [os.path.join(given.at, name + ".json") for name in ("held", *(step["name"] for step in plan["steps"]))]:
                if os.path.lexists(path):
                    steps.refuse_another(steps.kept(path, at.address), path, me)
            more.update({"me": me} if given.do == "look" else {})
            return {"look": look, "left": left, "write": write, "check": check, "back": back}[given.do](at, plan, some, given.at, pace, **more)
    except NoAnswer as stopped:
        send.tell("stopped before the end: %s" % stopped, "The same command goes on from what is there")
        return 1
    except Unfit as unfit:
        raise SystemExit(str(unfit))
