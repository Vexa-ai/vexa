"""How many, and how much together.

What may take seconds in the database has only a part of its connections: the rest stay free for what is quick. Each process counts for itself, as each has a pool of its own.
"""

import collections
import contextlib
import re
import threading

from core.api.nodes import asked, link_kinds
from core.api.nodes.find import condition_of, own_or_itself, step_of, ways_of
from core.api.request import outside, time_limit
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

FIELD = re.compile(r"record(\.[A-Za-z_][A-Za-z0-9_]{0,63}){1,6}")
EVERY = ("hour", "day", "week", "month")
FREE = threading.Condition()
AT_WORK: collections.Counter = collections.Counter()    # who -> how many of their large counts are going on


def tally(caller, where, by=None, bucket=None, of=None):
    """* How many Nodes, or how much together: by one or two fields, and by time. It counts what `find` would find."""
    where = asked.only(where, ("kind", "words", "where", "within", "linked"), "where")
    condition_of(where.get("where"))
    where = {**where, "linked": ways_of(where.get("linked"))}
    by = fields_by(by)
    if bucket is not None:
        asked.only(bucket, ("time", "every", "from", "to"), "bucket")
        field_of(bucket.get("time"), "bucket.time")
        if bucket.get("every") not in EVERY:
            raise asked.refuse("bucket.every is %s" % ", ".join(EVERY))
        if asked.time_of(bucket.get("from"), "bucket.from") is None or asked.time_of(bucket.get("to"), "bucket.to") is None:
            raise asked.refuse("bucket has a time to begin from and one to end with")
    if of is not None:
        field_of(of, "of")
    with as_caller(caller) as base:
        if not _looks_somewhere(base, where):
            return {"buckets": [], "counted": 0, "partial": False}
        [(answer,)] = base.execute("SELECT core_tally(%s::jsonb, %s::text[], %s::jsonb, %s)",
                                   (asked.as_json(where), by, asked.as_json(bucket), of))
    return answer


def by_ladder(caller, ladder, counts):
    """* How much hangs on each step of a ladder, all below it counted in: of every place the people, the companies and the open deals, by one question."""
    asked.only(ladder, ("kind", "link", "fields", "under"), "ladder")
    of_the_ladder = {"kind": asked.words_of([ladder.get("kind")], "ladder.kind")[0], "link": link_kinds.number_of_packages(ladder.get("link")), "fields": asked.fields_of(ladder.get("fields")) or [],
                     "under": None if ladder.get("under") is None else asked.id_of(ladder["under"], "ladder.under")}
    counts = [_count(one) for one in asked.list_of(counts, 5, "counts")]
    with _slow_count(caller), as_caller(caller) as base:
        for one in counts:
            if not _looks_somewhere(base, one["where"]):
                one["any"] = []
        [(answer,)] = base.execute("SELECT core_tally_ladder(%s::jsonb, %s::jsonb)", (asked.as_json(of_the_ladder), asked.as_json(counts)))
    return answer


@contextlib.contextmanager
def _slow_count(caller):
    """Waits for its turn, but no longer than the request has left. Where there are two places or more, nobody has them all."""
    settings = outside.outside().settings
    who, places = caller.person, max(1, settings["pool_max"] * settings["pool_for_counts"] // 100)
    with FREE:
        if not FREE.wait_for(lambda: AT_WORK.total() < places and AT_WORK[who] < max(1, places - 1), time_limit.time_left()):
            raise Refusal(503, "busy", "Too many large counts are going on. Ask again in a moment, and for less at once: under one step of the ladder, or fewer counts.")
        AT_WORK[who] += 1
    try: yield
    finally:
        with FREE:
            AT_WORK[who] -= 1
            if not AT_WORK[who]: del AT_WORK[who]
            FREE.notify_all()


def _looks_somewhere(base, where):
    """Puts into `where` the very Collection to look into. False: my Group's own of it is not made yet, so nothing lies in it."""
    if where.get("within") is None:
        return True
    where["within"] = own_or_itself(base, asked.id_of(where["within"], "where.within"))
    return where["within"] is not None


def _count(said):
    asked.only(said, ("where", "any", "of", "by"), "one of counts")
    where = dict(asked.only(said.get("where"), ("kind", "words", "where", "within"), "where"))
    condition_of(where.get("where"))
    ways = [[step_of(step, upto=False) for step in asked.list_of(way, 3, "a way of counts")] for way in asked.list_of(said.get("any"), 3, "any")]
    return {"where": where, "any": ways, "of": None if said.get("of") is None else field_of(said["of"], "of"), "by": fields_by(said.get("by"))}


def fields_by(by):
    if by is None:
        return None
    return [field_of(field, "by") for field in asked.list_of(by, 2, "by")]


def field_of(field, name):
    """A field of the text of a Node, `record.` before it."""
    if not isinstance(field, str) or not FIELD.fullmatch(field):
        raise asked.refuse("%s is record.<field>" % name)
    return field
