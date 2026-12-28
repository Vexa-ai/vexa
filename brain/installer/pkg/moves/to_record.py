"""The mover for values that become a record of their own: a web address on a shop becomes a page that the shop links to.

    {"type": "Shop", "field": "website", "make": "Page", "as": "url", "set": {"category": "website"}, "holds": "web", "link": 179}
    field   the field whose value names the new record: one record is made for one value
    make    the Type of the records to make
    as      that value's name there, such as url
    with    other fields that go along, each under its name there. An empty one is left out
    set     what every record made says besides
    holds   what the value has to be, as in to_fact.py; a record whose value is something else is left and listed
    link    the link's code, 100 or more: such a link gives nobody sight
    dir     "in": the link runs from the made record to this one; "out" when not said
    into    the one collection the made records are filed in. Without it each is filed wherever its own record is

A live record of that Type that holds the same value and says nothing else in these fields is linked as it is, never made twice and never
changed. A record that is linked to it already needs nothing. When this file made a link and somebody took it out since, or ended or changed
the record it went to, the line is left and listed, and no second record is made. The fields stay in the old record.

A record is left, and listed, when its value fits several records or an ended one; when the one it fits says something else in these
fields; when the one it fits, or the one that another record of the same value gets, is not filed in every collection that this record is
filed in (or in `into`), for whoever sees this record there would not see that one; when it is linked already to another one that says the
same as `set`; or when it is filed nowhere, or not in `into`.

Who sees what. A made record is filed only in a collection that its own record is filed in. Whoever sees through that collection saw the old
record, and the value on it, before; nobody else sees the new one but the person who ran this. Somebody who was given the old record
itself, by its own grant, does not see the new one: they go on reading the value in the field.

The way back takes out the link. No record is ended, so a made record stays, and is named; the same dry run finds it again and links it. A
made record that somebody changed since is left, linked, and listed.
"""
from . import batches
from .automations import named_all
from .sent import NOT_KNOWN, Ours
from .records import Records, Unfit, body_of
from .batches import BATCH
from .to_fact import CALLED, HOLDS, empty
from .to_field import KIND, NAME
from .to_link import check_link, filed, fitting, link_op, linked, ours_now, unlinks, unseen

ELSEWHERE = "the %s of this value is not filed where this record is"
MAY = {"with": {}, "set": {}, "holds": None, "dir": "out", "into": None}    # what a move may leave out, and what that means
MOVE = {"type", "field", "make", "as", "link", *MAY}                        # what a move says


def check(move):
    check_link(move)
    for kind in (move["type"], move["make"]):
        if not (isinstance(kind, str) and KIND.fullmatch(kind)):
            raise Unfit("a Type is named by its name")
    if move["type"] == move["make"]:
        raise Unfit("the records made are of another Type")
    names = [move["as"], *move["with"], *move["set"]]
    for name in [move["field"], *move["with"].values(), *names]:
        if not (isinstance(name, str) and NAME.fullmatch(name)) or name == "kind":
            raise Unfit("%s is a field's name, never kind" % name)
    if len(set(names)) != len(names):
        raise Unfit("the record made says one name twice")
    if move["holds"] not in HOLDS:
        raise Unfit("holds is %s" % ", ".join(sorted(filter(None, HOLDS))))
    if not (move["into"] is None or isinstance(move["into"], str)):
        raise Unfit("into is one record's id")


class Made:
    """the records of the Type that is made, by the value that names them"""

    def __init__(self, records, name):
        self.name, self.bodies, self.found, self.ended, self.filed = name, {}, {}, set(), {}
        for record in records:
            self.add(record["id"], body_of(record), filed(record), record.get("ended"))

    def add(self, record_id, body, into, ended=None):
        self.bodies[record_id], self.filed[record_id] = body, set(into)
        if ended:
            self.ended.add(record_id)
        if isinstance(body.get(self.name), (str, int)):
            self.found.setdefault(body[self.name], set()).add(record_id)

    def again(self, brain, kind, values):
        """what these values fit at this moment, and not when the run began"""
        for record_id, record in fitting(brain, kind, [self.name], self.found, values):
            self.ended.discard(record_id)
            self.filed.pop(record_id, None)
            held = self.bodies.pop(record_id, {}).get(self.name)
            if isinstance(held, (str, int)):
                self.found[held].discard(record_id)
            if record:
                self.add(record_id, body_of(record), filed(record), record.get("ended"))

    def one(self, value):
        """(the one live record's id or None, why not)"""
        fits = self.found.get(value, set()) if isinstance(value, (str, int)) else set()
        live = sorted(fits - self.ended)
        if len(live) > 1:
            return None, "fits several: %s" % ", ".join(live)
        return (live[0], None) if live else (None, "fits an ended one: %s" % ", ".join(sorted(fits)) if fits else None)


def wanted(record, move):
    """the record to be made, or None when the field is empty"""
    body = body_of(record)
    if empty(body.get(move["field"])):
        return None
    return {"kind": move["make"], move["as"]: body[move["field"]], **move["set"],
            **{name: body[field] for name, field in move["with"].items() if not empty(body.get(field))}}


def look(record, move, made):
    """what one record needs: {"value", "make": the body, "there": the id of the one there is or None, "into": where a new one is filed};
    {"left": why, "value"}; or None, nothing"""
    want = None if record.get("ended") else wanted(record, move)
    if want is None:
        return None
    value = want[move["as"]]
    left = lambda why: {"left": why, "value": value}
    if not isinstance(value, (str, int)) or not HOLDS[move["holds"]](value):
        return left("its value is no %s" % (CALLED[move["holds"]] if move["holds"] else "text or number"))
    there, why = made.one(value)
    if why:
        return left(why)
    ends = {end for end in linked(record, move) if end in made.bodies and end not in made.ended}
    if there in ends:
        return None
    if there and any(made.bodies[there].get(name) != held for name, held in want.items()):
        return left("the %s there says something else: %s" % (move["make"], there))
    others = sorted(end for end in ends if all(made.bodies[end].get(name) == held for name, held in move["set"].items()))
    if others:
        return left("already linked to another %s: %s" % (move["make"], ", ".join(others)))
    own = sorted(filed(record))
    into = [move["into"]] if move["into"] in own else [] if move["into"] else own
    if not into:
        return left("it is not filed in the collection named" if move["into"] else "it is filed nowhere")
    if there and not set(into) <= made.filed[there]:
        return left("%s: %s" % (ELSEWHERE % move["make"], there))
    return {"value": value, "make": want, "there": there, "into": into}


def touches(move):
    """what the move and its way back do that may start an Automation (automations.py)"""
    return {"makes": [move["make"]], "unlinks": [(move["type"], move["link"]), (move["make"], move["link"])]}


def dry_run(brain, move, named=()):
    """the plan: {"move", "write": [{id, rev, value, make, there, into}], "left": [{id, why, value}], "nothing": n, "automations": [name]}.
    Reads only. Refused while an Automation that the move sets off is not among `named`"""
    check(move)
    automations = named_all(brain, touches(move), named)
    made, asked = Made(brain.ever_of_kind(move["make"]), move["as"]), {}
    plan = {"move": move, "write": [], "left": [], "nothing": 0, "automations": automations}
    for record in brain.of_kind(move["type"]):
        needs = look(record, move, made)
        if needs and "make" in needs:
            body, into = asked.setdefault(needs["value"], (needs["make"], needs["into"]))
            if body != needs["make"]:
                needs = {"left": "another record asks for the same %s with other values" % move["make"], "value": needs["value"]}
            elif not needs["there"] and not set(needs["into"]) <= set(into):
                needs = {"left": ELSEWHERE % move["make"], "value": needs["value"]}
        if needs is None:
            plan["nothing"] += 1
        elif "left" in needs:
            plan["left"].append({"id": record["id"], "why": needs["left"], "value": needs["value"]})
        else:
            plan["write"].append(dict(needs, id=record["id"], rev=record["rev"]))
    return plan


def whole(step):
    """whether a line of the file has the form of a dry run's"""
    return (isinstance(step, dict) and isinstance(step.get("id"), str) and type(step.get("rev")) is int and isinstance(step.get("make"), dict)
            and "value" in step and "there" in step and isinstance(step.get("into"), list)
            and all(isinstance(one, str) for one in step["into"]))


def changed(record, step, move, made):
    """why a step no longer holds; "already" when nothing is left to do; None when it holds: worked out again, it is what the file says"""
    if record is None or record.get("ended"):
        return "it has ended or is out of sight since the dry run"
    if body_of(record).get("kind") != move["type"]:
        return "it is no %s" % move["type"]
    there = made.one(step["value"])[0]
    if there and there in linked(record, move):
        return "already"
    if record["rev"] != step["rev"] or wanted(record, move) != step["make"]:
        return "changed since the dry run"
    needs = look(record, move, made) or {"left": "it needs nothing now"}
    if "left" in needs:
        return "since the dry run: %s" % needs["left"]
    if step["there"] not in (None, needs["there"]):
        return "the value now means another record than the file says"
    if not needs["there"] and needs["into"] != step["into"]:
        return "it is filed elsewhere since the dry run"
    return None


def write(brain, plan, sent=Ours(), batch=BATCH, watch=None):
    """what the plan lists, as far as it still stands; sent: what sent.py says is this file's by now. The answer is batches.write()'s"""
    move, lines = batches.opened(plan, MOVE, check)
    made, new, coming = None, [], {}

    def before(some):
        """all of them once, and before each batch again those that its values fit: somebody may have made one"""
        nonlocal made
        made = made or Made(brain.ever_of_kind(move["make"]), move["as"])
        made.again(brain, move["make"], [step["value"] for step in some])

    def stands(record, step):
        """coming: where this batch files what it makes, so that no later line of it takes a record that is filed elsewhere"""
        why = changed(record, step, move, made)
        if why is None and made.one(step["value"])[0] is None and not set(step["into"]) <= set(coming.setdefault(step["value"], step["into"])):
            why = "since the dry run: %s" % (ELSEWHERE % move["make"])
        return why if why == "already" else sent.past(step["id"], move["link"], move["dir"]) or why

    def ops_of(some):
        """a value that two records of one batch share is made once"""
        ops, names = [], {}
        new.clear()
        coming.clear()
        for step, _ in some:
            end = made.one(step["value"])[0] or names.get(step["value"])
            if end is None:
                end = names[step["value"]] = "made%d" % len(names)
                new.append((len(ops), step))
                ops.append({"op": "node", "as": end, "body": step["make"]})
                ops += [{"op": "link", "src": end, "dst": folder, "kind": "in"} for folder in step["into"]]
            ops.append(link_op("link", step["id"], end, move))
        return ops

    def landed(_, results):
        for at, step in new:
            made.add(results[at]["id"], step["make"], step["into"])

    return batches.write(brain, lines, whole, stands, ops_of, batch, before, landed, watch)


def back(brain, plan, sent, batch=BATCH, watch=None):
    """the links that write() made, taken out; the records it made stay. The answer is batches.back()'s"""
    move, lines = batches.opened(plan, MOVE, check)
    made = Made(brain.ever_of_kind(move["make"]) if lines else (), move["as"])

    def undo(record, step):
        ends, hidden, doubtful = ours_now(brain, record, move, sent)           # a link made by hand is not looked at
        if doubtful & set(made.bodies):
            return [], NOT_KNOWN
        changed_since = [end for end in ends if any(made.bodies.get(end, {}).get(name) != held for name, held in step["make"].items())]
        if changed_since:
            return [], "its %s has changed since: %s" % (move["make"], ", ".join(changed_since))
        return unlinks(step["id"], ends, move), unseen(hidden)

    def stays(record, step):
        there = made.one(step["value"])[0]
        return {there: "the %s that was made" % move["make"]} if there in sent.made else {}

    return batches.back(brain, lines, sent, whole, undo, batch, stays, watch)


def records_for(at, move, **pace):
    return Records(at, filed=True, **pace)

