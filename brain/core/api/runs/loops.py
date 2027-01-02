"""Does an Automation chase itself, or another, in a ring?

What an Automation writes may start another one, and so on: that is a chain. Each write carries its chain in its cause:
  id     what began it: a change, an event, a start by the clock
  by     on whom it counts: who made that change; for an event the Node it came to
  seen   a short mark for each write so far, and one for each time a Step ran
"""

import hashlib
import json

from core.api.runs.outcome import Ended


def new_chain(id, by): return {"id": id, "by": by, "seen": []}


def cause_of(run, automation):
    """What the history says of why this run writes."""
    start = run.input
    cause = {"automation": automation.id, "rev": automation.rev, "item": run.id, "depth": start["depth"], "chain": start["chain"]}
    return {**cause, "event": start["event"]} if "event" in start else cause


class Chain:
    """What one run knows of the chain it stands in."""

    def __init__(self, cause, limits):
        self.cause, self.limits, self.seen = cause, limits, list(cause["chain"]["seen"])
        self.ran = set()        # the Steps this run counted already: one done for many Nodes came once

    def seen_before(self, step, which):
        """For one Step -> the function it asks before each write: (node, what) gives the cause of that write, or ends the run.

        The same write a second time is a ring. A Step that writes something new each time, such as the time it is, is found by how often it came.
        which: which of many it is done for, or ""."""
        automation = self.cause["automation"]

        def cause_of_write(node, what):
            this_step, this_write = _mark(automation, step), _mark(automation, step, which, node, what)
            came_too_often = this_step not in self.ran and self.seen.count(this_step) >= self.limits["ring_again"]
            if this_write in self.seen or came_too_often or len(self.seen) >= self.limits["ring_writes"]: raise Ended("refused", "ring")
            if this_step not in self.ran: self.seen.append(this_step)
            self.ran.add(this_step)
            self.seen.append(this_write)
            return {**self.cause, "chain": {**self.cause["chain"], "seen": list(self.seen)}}
        return cause_of_write

    def stands(self): return list(self.seen), set(self.ran)

    def back_to(self, stood):
        """A Step that is done again from its beginning is not its own ring."""
        self.seen, self.ran = list(stood[0]), set(stood[1])


def _mark(*parts): return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]
