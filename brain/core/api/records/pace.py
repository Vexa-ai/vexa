"""How fast the fills of older rows go beside the work. Read once at start from the environment; a value that is not a number in its range
stops the process at start, saying which.

DRAIN_REST    after a fill's call, the next fill waits this many times as long as the call took: a fill has at most 1 / (1 + DRAIN_REST)
              of one core of the database. 3 by default; a large multiple brings the fills near to standing still.
DRAIN_REST_S  the longest rest before the search queue is looked at again: the queue's pairs are indexed within it whatever the fills'
              rest, and the drain stays counted as live (the writers index themselves after 30 s without it). 5 s by default.
"""
import os


def number(name, default, low, high):
    """the environment's value of name, or default when it is not set -> float; SystemExit when it is not a number in [low, high]"""
    raw = os.environ.get(name, "").strip()
    if not raw: return float(default)
    try: v = float(raw)
    except ValueError: raise SystemExit("%s=%r is not a number" % (name, raw))
    if not low <= v <= high: raise SystemExit("%s=%s is outside %s to %s" % (name, raw, low, high))
    return v


DRAIN_REST = number("DRAIN_REST", 3, 0, 100000)
DRAIN_REST_S = number("DRAIN_REST_S", 5.0, 0.25, 25.0)


def shown():
    """the pace in force, for /readyz"""
    return {"rest": DRAIN_REST, "rest_s": DRAIN_REST_S}
