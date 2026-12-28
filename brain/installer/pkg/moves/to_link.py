"""The mover: a field that holds another record's id, key or name becomes a link to that record, for the records of one Type.

    {"type": "Loan", "field": "book_name", "target": "Book", "by": ["name"], "link": 103}
    target   the Type of the records the field speaks of
    by       what the field holds: ["id"], or the target's own fields to look the value up in, such as ["name", "aliases"]. The whole value
             has to be the same; nothing is guessed from a part of it or from upper and lower case
    link     the link's code
    dir      "in": the link runs from the target to the record; "out" when not said
    unless   a field of the record that holds the target's id. When it is filled, it decides: a record whose two fields disagree, or whose
             id fits none, is left and listed

The field stays as it was, for the pages and tools that still read it. The write works each record out again just before, and writes only
what comes out as the file says: a record at another revision, a target that no longer holds the value or a value that fits a second one
by now is left and listed. There is no edit to carry the revision: a change in the moment between the last read and the write is not seen.

A record is left, and listed, when its value fits no record or several, when what it fits has ended, when it is itself, when a link of
this code already goes to another record of that Type, or when one value of a list cannot be resolved. A match by anything but the id
counts only when the record and what it fits are filed in one collection, or when `unless` says the same record. Even so it is not certain:
a record of the same name that is hidden from the person who runs this cannot be seen, so run it as somebody who sees them all.

Who sees what. Sight comes only from the core's own links (member, see, change, in), and those are refused here: so is the link that
lands a package. A link of code 100 and up gives nobody a record, and it is shown only to a person who may see both ends. The core's own
history says that a link was added, to a person who may change the record; to what, only when they may see that end too.

The way back takes out the links that this file made and no way back has taken out since; a link that was there before, or that somebody
made by hand after a way back, stays. One to a record that has ended since is taken out as well, and one to a record that is out of sight
now is listed, for it may stand. A link that this file made and somebody took out since is not made again, however often write is given;
only a back and a write after it make it again, and not even they when the back found it gone: make that link by hand.
"""
from . import batches
from .automations import named_all
from .sent import NOT_KNOWN, Ours
from .records import Records, Unfit, body_of
from .batches import BATCH

CODES = range(100, 1000)        # the links that give no sight
MAY = {"dir": "out", "unless": None}                                    # what a move may leave out, and what that means
MOVE = {"type", "field", "target", "by", "link", *MAY}                  # what a move says
APART = "shares no collection with the one it fits"
UNSEEN = "matched among the records you may see: one of the same name that is hidden from you is not known here, so no match by name is certain"
LANDING = 110                   # a package's landing: made by an install only


def check(move):
    if not all(isinstance(move[word], str) and move[word] for word in ("type", "field", "target")):
        raise Unfit("type, field and target are names")
    if not (isinstance(move["by"], list) and move["by"] and all(isinstance(one, str) for one in move["by"])) or not isinstance(move["unless"], (str, type(None))):
        raise Unfit("by is a list of the target's fields, or [\"id\"]; unless is one field")
    check_link(move)


def check_link(move):
    code = move["link"]
    if move["dir"] not in ("out", "in"):
        raise Unfit("dir is out or in")
    if type(code) is not int or code not in CODES or code == LANDING:
        raise Unfit("link code %s: a field becomes a link of code %d to %d that is not %d. A lower code decides who sees and changes a record"
                    % (code, CODES[0], CODES[-1], LANDING))


def empty(value):
    return value in (None, "", [])


def several(value):
    return value if isinstance(value, list) else [value]


def filed(record):
    """the collections a record is filed in"""
    return {f["dst"] for f in record.get("filed_in") or ()}


def apart(record, move, ends, targets):
    """the ends that the record's value fits and that share no collection with it; none when the value is an id"""
    return [] if move["by"] == ["id"] else [end for end in ends if not filed(record) & targets.filed.get(end, set())]


def fitting(brain, kind, fields, found, values):
    """[(id, the record as it is now, None when it is out of sight)] of those that fitted one of these values so far, and of those that do now"""
    values = {value for value in values if value and type(value) in (str, int)}
    ids = {i for value in values for i in found.get(value, ())} | set(brain.holding(kind, fields, sorted(values, key=str)) if fields != ["id"] else ())
    brain.refresh(sorted(ids))
    return [(i, brain.get(i)) for i in sorted(ids)]


class Targets:
    """the records a value may mean, by what the field holds"""

    def __init__(self, records, by):
        self.by, self.ids, self.ended, self.filed, self.said, self.found = by, set(), set(), {}, {}, {}
        self.take(records)

    def take(self, records):
        for record in records:
            i = record["id"]
            self.ids.add(i)
            self.ended |= {i} if record.get("ended") else set()
            self.filed[i], self.said[i] = filed(record), {i} if self.by == ["id"] else self.values(record)
            for value in self.said[i]:
                self.found.setdefault(value, set()).add(i)

    def drop(self, record_id):
        self.ids.discard(record_id)
        self.ended.discard(record_id)
        self.filed.pop(record_id, None)
        for value in self.said.pop(record_id, ()):
            self.found[value].discard(record_id)

    def again(self, brain, kind, values):
        """what these values fit at this moment, and not when the run began"""
        for record_id, record in fitting(brain, kind, self.by, self.found, values):
            self.drop(record_id)
            self.take([record] if record else [])

    def values(self, record):
        body, out = body_of(record), set()
        for field in self.by:
            held = body.get(field)
            out |= {v for v in several(held) if isinstance(v, str) and v}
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
    for one in several(value):
        end, why = targets.one(one)
        if end == record["id"]:
            end, why = None, "names itself"
        if end is None:
            unfit.append(why)
        elif end not in ends:
            ends.append(end)
    if unfit:
        return {"left": "; ".join(unfit), "value": value}
    named = body_of(record).get(move["unless"]) if move["unless"] else None
    if not empty(named) and sorted(map(str, several(named))) != sorted(ends):
        return {"left": "%s says another record, or one that is not there" % move["unless"], "value": value}
    there = linked(record, move)
    other = sorted((there & targets.ids) - set(ends) - targets.ended)
    if other and not isinstance(value, list):
        return {"left": "already linked to another %s: %s" % (move["target"], ", ".join(other)), "value": value}
    links = [end for end in ends if end not in there]
    if empty(named) and apart(record, move, links, targets):
        return {"left": "%s: %s" % (APART, ", ".join(apart(record, move, links, targets))), "value": value}
    return {"value": value, "to": ends, "links": links} if links else None


def linked(record, move):
    """the ends that the record's links of this code and direction go to"""
    return {l["id"] for l in record.get("links") or () if l.get("kind") == move["link"] and l.get("dir") == move["dir"]}


def touches(move):
    """what the move and its way back do that may start an Automation (automations.py)"""
    return {"unlinks": [(move["type"], move["link"]), (move["target"], move["link"])]}


def dry_run(brain, move, named=()):
    """the plan: {"move", "write": [{id, rev, value, to, links}], "left": [{id, why, value}], "nothing": n, "automations": [name]}. Reads
    only. Refused while an Automation that the move sets off is not among `named`"""
    check(move)
    automations = named_all(brain, touches(move), named)
    targets = Targets(brain.ever_of_kind(move["target"]), move["by"])
    plan = {"move": move, "write": [], "left": [], "nothing": 0, "automations": automations}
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
    return [link_op("link", step["id"], end, move) for end in step["links"]]


def link_op(op, record_id, end, move):
    src, dst = (record_id, end) if move["dir"] == "out" else (end, record_id)
    return {"op": op, "src": src, "dst": dst, "kind": move["link"]}


def write(brain, plan, sent=Ours(), batch=BATCH, watch=None):
    """what the plan lists, as far as it still stands; sent: what sent.py says is this file's by now. The answer is batches.write()'s"""
    move, lines = batches.opened(plan, MOVE, check)
    targets = None

    def before(some):
        """all targets once, and before each batch again those that its values fit: another one of the same name may have come"""
        nonlocal targets
        targets = targets or Targets(brain.ever_of_kind(move["target"]), move["by"])
        targets.again(brain, move["target"], [one for step in some for one in several(step["value"])])

    def stands(record, step):
        why = changed(record, step, move, targets)
        return why if why == "already" else sent.past(step["id"], move["link"], move["dir"]) or why

    return batches.write(brain, lines, whole, stands, lambda some: [op for step, _ in some for op in ops_of(step, move)], batch, before,
                       watch=watch)


def ours_now(brain, record, move, sent):
    """what is there of this file's links on this record: (their ends; the ends that are out of sight, so that nobody can tell; the ends of
    links of which it is not known whether they are this file's). A link that somebody took out is in none of them"""
    ours, there = sent.ends(record["id"], move["link"], move["dir"]), linked(record, move)
    if ours - there or record["id"] in sent.unsure:                 # one whose other end has ended is shown only when it is asked for
        there |= linked(brain.with_ended(record["id"]) or {}, move)
    gone = sorted(ours - there)
    brain.refresh(gone)
    return sorted(ours & there), [end for end in gone if brain.get(end) is None], there - ours if record["id"] in sent.unsure else set()


def unseen(ends):
    return "a link that this file made goes to a record out of your sight, and may stand: %s" % ", ".join(ends) if ends else None


def unlinks(record_id, ends, move):
    return [link_op("unlink", record_id, end, move) for end in ends]


def back(brain, plan, sent, batch=BATCH, watch=None):
    """the links that write() made, taken out. The answer is batches.back()'s"""
    move, lines = batches.opened(plan, MOVE, check)

    def undo(record, step):
        ends, hidden, doubtful = ours_now(brain, record, move, sent)
        if doubtful & set(step["links"]):
            return [], NOT_KNOWN
        return unlinks(step["id"], ends, move), unseen(hidden)

    return batches.back(brain, lines, sent, whole, undo, batch, watch=watch)


def whole(step):
    """whether a line of the file has the form of a dry run's"""
    texts = lambda value: isinstance(value, list) and all(isinstance(v, str) for v in value)
    return (isinstance(step, dict) and isinstance(step.get("id"), str) and type(step.get("rev")) is int and "value" in step
            and texts(step.get("to")) and texts(step.get("links")))


def changed(record, step, move, targets):
    """why a step no longer holds; "already" when nothing is left to do; None when it holds: worked out again, it is what the file says"""
    if record is None or record.get("ended"):
        return "it has ended or is out of sight since the dry run"
    body = body_of(record)
    if body.get("kind") != move["type"]:
        return "it is no %s" % move["type"]
    if step["to"] and set(step["to"]) <= linked(record, move):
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
    return None


def records_for(at, move, **pace):
    return Records(at, filed=move["by"] != ["id"], **pace)

