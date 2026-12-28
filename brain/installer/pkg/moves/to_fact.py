"""The mover for a value that becomes a fact: what a field of a record says is written as a fact on the same record.

    {"type": "Shop", "field": "staff", "fact": "headcount", "as": "count", "with": {"note": "staff_note"}, "holds": "number"}
    fact   the fact's kind, as the package's pages read it
    as     the fact's name for the value, such as text or count
    with   other fields of the record that go into the same fact, each under its name there
    set    what every such fact says besides: {"src": "other"}
    holds  what the value has to be: text, number (a whole one above 0), list (of texts), web (a whole https address), linkedin (one on
           linkedin.com), picture (an https address, or bytes that the brain keeps). A record whose value is something else is left and listed

A record that has the very fact already needs none, so a second write writes nothing. A page shows the newest fact of a kind. So a record
that already has another fact of that kind, or one of <kind>_removed, is left and listed: the old value would stand over what somebody said
since. The field stays as it was.

Who sees what. A fact is read by whoever may see the record, as the field was; nobody gains or loses sight of the record. But a value in a
field that no page shows is seen by few, and a fact by everyone who opens the page. Name no field whose value the record's readers should
not find there. A fact says who wrote it and when: the person who ran this, now.

A fact is never taken back by the brain, so the way back changes nothing and names each fact that stays. There is no edit to carry the
revision: a fact that somebody else writes in the moment between the last read and the write is not seen, and the old value then stands
above it.
"""
import re
from urllib.parse import urlsplit

from . import batches
from .automations import named_all
from .records import Records, Unfit, body_of
from .batches import BATCH
from .to_field import KIND, NAME
from .to_link import empty

MAY = {"with": {}, "set": {}, "holds": None}                # what a move may leave out, and what that means
MOVE = {"type", "field", "fact", "as", *MAY}                # what a move says
SOURCE = "pkg.moves moves"
FACT = re.compile(r"[a-z][a-z0-9_]{0,63}")
WEB_MAX = 500
BYTES = re.compile(r"/v1/bytes/[0-9a-f-]{36}")


def web(value, query=False, most=WEB_MAX):
    """a whole public address and nothing more: what a reader would open as it stands. query: one with a query will do"""
    if not isinstance(value, str) or len(value) > most or any(c.isspace() for c in value):
        return False
    try:
        at = urlsplit(value)
        at.port                                         # an address with an unreadable port raises here
    except ValueError:
        return False
    return at.scheme == "https" and "." in (at.hostname or "") and not (at.username or at.password or at.fragment) and (query or not at.query)


def picture(value):
    return web(value, query=True, most=2000) or isinstance(value, str) and bool(BYTES.fullmatch(value))


HOLDS = {
    None: lambda v: True,
    "text": lambda v: isinstance(v, str) and bool(v.strip()),
    "number": lambda v: type(v) is int and v > 0,
    "list": lambda v: isinstance(v, list) and all(isinstance(one, str) and one.strip() for one in v),
    "web": web,
    "linkedin": lambda v: web(v) and urlsplit(v).hostname in ("linkedin.com", "www.linkedin.com"),
    "picture": picture,
}
CALLED = {None: "value", "text": "text", "number": "whole number above 0", "list": "list of texts", "web": "whole https address",
          "linkedin": "whole address on linkedin.com", "picture": "address of a picture"}


def check(move):
    if not (isinstance(move["type"], str) and KIND.fullmatch(move["type"])):
        raise Unfit("the Type is a Type's name")
    for name in [move["field"], move["as"], *move["with"], *move["with"].values(), *move["set"]]:
        if not (isinstance(name, str) and NAME.fullmatch(name)) or name == "kind":
            raise Unfit("%s is a field's name, never kind" % name)
    if move["holds"] not in HOLDS:
        raise Unfit("holds is %s" % ", ".join(sorted(filter(None, HOLDS))))
    if not (isinstance(move["fact"], str) and FACT.fullmatch(move["fact"])):
        raise Unfit("fact is a fact's kind")
    names = [move["as"], *move["with"], *move["set"]]
    if len(set(names)) != len(names):
        raise Unfit("the fact says one name twice")


def kinds_of(move):
    """the kinds of facts that have a say in this move"""
    return move["fact"], move["fact"] + "_removed"


def held(record, move):
    """{field: value} of the move's fields that the record holds"""
    body = body_of(record)
    return {f: body[f] for f in [move["field"], *move["with"].values()] if not empty(body.get(f))}


def fact_of(values, move):
    return {"kind": move["fact"], move["as"]: values[move["field"]], **move["set"],
            **{name: values[field] for name, field in move["with"].items() if field in values}}


def look(record, move):
    """what one record needs: {"fact"}; {"left": why, "value"}; or None, nothing"""
    values = held(record, move)
    if record.get("ended") or move["field"] not in values:
        return None
    value = values[move["field"]]
    if not HOLDS[move["holds"]](value):
        return {"left": "its value is no %s" % CALLED[move["holds"]], "value": value}
    fact, facts = fact_of(values, move), [body_of(f) for f in record.get("facts") or () if f.get("source") != "core"]
    if fact in facts:
        return None
    others = [f["kind"] for f in facts if f.get("kind") in kinds_of(move)]
    if others:
        return {"left": "it has another %s fact" % others[0], "value": value}
    return {"fact": fact}


def touches(move):
    """what the move and its way back do that may start an Automation (automations.py)"""
    return {"facts": [(move["type"], move["fact"])]}


def dry_run(brain, move, named=()):
    """the plan: {"move", "write": [{id, rev, fact}], "left": [{id, why, value}], "nothing": n, "automations": [name]}. Reads
    only. Refused while an Automation that the move sets off is not among `named`"""
    check(move)
    plan = {"move": move, "write": [], "left": [], "nothing": 0, "automations": named_all(brain, touches(move), named)}
    for record in brain.of_kind(move["type"]):
        needs = look(record, move)
        if needs is None:
            plan["nothing"] += 1
        elif "left" in needs:
            plan["left"].append({"id": record["id"], "why": needs["left"], "value": needs["value"]})
        else:
            plan["write"].append(dict(needs, id=record["id"], rev=record["rev"]))
    return plan


def there(record, step):
    return step["fact"] in [body_of(f) for f in record.get("facts") or ()]


def whole(step):
    """whether a line of the file has the form of a dry run's"""
    return isinstance(step, dict) and isinstance(step.get("id"), str) and type(step.get("rev")) is int and isinstance(step.get("fact"), dict)


def changed(record, step, move):
    """why a step no longer holds; "already" when nothing is left to do; None when it holds: worked out again, it is what the file says"""
    if record is None or record.get("ended"):
        return "it has ended or is out of sight since the dry run"
    if body_of(record).get("kind") != move["type"]:
        return "it is no %s" % move["type"]
    if there(record, step):
        return "already"
    if record["rev"] != step["rev"]:
        return "changed since the dry run"
    needs = look(record, move) or {"left": "it needs nothing now"}
    if "left" in needs:
        return "since the dry run: %s" % needs["left"]
    if needs["fact"] != step["fact"]:
        return "the file's fact is not the one it needs now"
    return None


def write(brain, plan, sent=None, batch=BATCH, watch=None):
    """what the plan lists, as far as it still stands; the answer is batches.write()'s. sent is not asked: the record itself tells what was done"""
    move, lines = batches.opened(plan, MOVE, check)
    return batches.write(brain, lines, whole, lambda record, step: changed(record, step, move),
                       lambda some: [{"op": "fact", "node": step["id"], "body": step["fact"], "source": SOURCE} for step, _ in some], batch, watch=watch)


def back(brain, plan, sent, batch=BATCH, watch=None):
    """nothing is undone: the facts that write() made stay, and are named. The answer is batches.back()'s"""
    _, lines = batches.opened(plan, MOVE, check)
    return batches.back(brain, lines, sent, whole, lambda record, step: ([], None), batch,
                      lambda record, step: {step["id"]: "its %s fact" % step["fact"].get("kind")} if there(record, step) else {}, watch)


def records_for(at, move, **pace):
    return Records(at, facts=kinds_of(move), **pace)

