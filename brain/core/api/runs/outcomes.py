"""How a run ends: done, nothing to do, refused, or failed and tried again."""

import re

REFUSED_BY: dict = {}   # refused runs by their reason word, at most REFUSED_WORDS words, for /readyz
REFUSED_WORDS = 40


class Refused(Exception):
    pass


class Failed(Exception):
    pass


# a step's condition is not met (require): the run stops there as done, with nothing written and nothing failed
class NothingDone(Refused):
    pass


NOTHING = ": nothing done"   # the last words of a NothingDone's text; its run's reason word is NOTHING_WORD
NOTHING_WORD = "nothing to do"
def resume_kind(node, mid):   # the kind of the cursor fact kept per for_each node and mapping (a mapping's next.resume)
    return "cursor:%s:%s" % (node, mid)
REDUCE_BATCH = 50   # ids in one read of linked nodes: records/nodes.py NODES_MAX
ONE_CALL = {"request": "request", "map": "map_hook", "reduce": "reduce_step", "agent": "agent"}   # actions run by one method of the Worker
OUTSIDE = ("request", "fetch_url", "keep_file_from", "agent")   # steps that reach outside the brain: never run again after a 409
BUSY = "the core refused it for now (%d)"   # a run ended by reads refused for now past the last pause: reason word "core refused"
STALE = "conflict: the target's revision changed between the step's read and its write, twice"   # reason word "conflict"


def stale(f):
    """A write refused because the node it edits has a newer revision than the step read (409 stale_revision)."""
    return getattr(f, "status", None) == 409 and (getattr(f, "extra", None) or {}).get("reason") == "stale_revision"
REASONS = (("not installed:", "not installed"),   # first, before any word its text has
           # why load() leaves one out; a checker's text may say "grant", so these come before it
           ("contract refused:", "contract refused"), ("not the operator's:", "not the operator's"),
           ("account target:", "account refused"), ("hop writer:", "hop refused"),   # before "grant", which their texts may hold
           ("grant was revoked or expired", "grant ended"), ("grant expired", "grant ended"), ("grant", "no grant"),
           ("loop:", "loop"), ("cap:", "cap"), ("limits:", "limits"), ("changed after", "changed after queued"), ("schedule has no trigger", "schedule reads the trigger"),
           ("broker:", None), ("agent:", "agent refused"), ("the core refused", "core refused"), ("internal error", "internal"), ("mapping", "mapping refused"),
           ("may not see", "no rights"), ("may not change", "no rights"), ("drift", "drift"), ("self-held", "identity not self-held"),
           ("only run_as", "not handed over"), ("in a collection", "not handed over"), ("copy", "copy refused"),
           ("conflict:", "conflict"))
RIGHTS_WORD = REASONS[3][1]   # what again() queues once more: the word of "account target:"


def reason_word(text, state):
    """A run record's reason, one fixed word: whoever sees an automation learns how its run went, never what the outside service, a person's
    grant or another node said."""
    head = text.split(";")[0]
    if state == "done" and head.endswith(NOTHING): return NOTHING_WORD   # a condition not met has its own word, not a failure's
    for part, word in REASONS:
        if part in head:
            if word: return word
            # the broker's own word, from its fixed vocabulary, not the outside service's text
            w = head.rsplit(": ", 1)[-1].strip() if head.count(": ") >= 2 else ""
            return ("broker failed" if state == "failed" else "broker refused") + (": " + w if re.fullmatch(r"[a-z][a-z0-9_]{0,47}", w) else "")
    return "not runnable" if state == "refused" else state
