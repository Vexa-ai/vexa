"""How did a run end?"""

import datetime

from core.api.language.condition import holds
from core.api.request.outside import this_moment
from core.api.request.refusal import Refusal
from core.api.runs.queue import still_mine, tell

# Seconds until a busy database or service is asked again, then each time twice as long. A restart of either is mostly over by the third time.
FIRST_WAIT = 15


class Ended(Exception):
    """The run ends here, by a rule of this folder and not by a refusal of another. `why` is one of the words that only a run has."""

    def __init__(self, state, why):
        super().__init__(why)
        self.state, self.why = state, why


def is_busy(error):
    """Asked again later it may go: a limit of time, a lock, a database or a service that does not answer. Anything else stays as it is."""
    return isinstance(error, Refusal) and error.status in (429, 503)


def how_it_ended(run, no, limits):
    """no: a Refusal, or Ended -> (state, why, until). With `until` it did not end: it waits so long and goes on after its last Step.
    None: another Worker has the run, and says how it ended."""
    if isinstance(no, Ended): return no.state, no.why, None
    if no.status == 409 and not tell(run, still_mine(run)): return None
    until = _come_again(run, no, limits)
    if until and run.tries >= limits["run_tries"]: return "failed", "too_many_tries", None
    if until: return "waiting", no.why, until
    if no.status == 401: return "refused", "nobody_there", None     # the Account it acts for has ended
    return ("failed" if no.status >= 500 else "refused"), no.why, None


def if_failed(automation, so_far):
    """What the Automation says to do then: its Steps for a failure whose condition holds -> [(number, Step)]."""
    said = [one if "step" in one else {"when": None, "step": one} for one in automation.body.get("on_fail") or []]
    return [(number, one["step"]) for number, one in enumerate(said) if holds(one["when"], so_far)]


def were_refused(whys):
    """For a run that did the rest: how many things were left out, and why, in words a person reads. whys: {why: how many}. None: nothing was."""
    if not whys: return None
    return "%d refused: %s" % (sum(whys.values()), ", ".join("%d %s" % (many, "does not fit" if why == "refused" else why.replace("_", " ")) for why, many in sorted(whys.items())))


def finish(run, state, why=None, step=None, wrote=0):
    """It is over. When another Worker has it by now, nothing is said."""
    result = {name: value for name, value in {"state": state, "why": why, "step": step, "wrote": wrote}.items() if value is not None}

    def word(base):
        if still_mine(run)(base): base.execute("SELECT core_finish_run(%s, %s, %s)", (run.id, run.lease, result))

    tell(run, word)


def try_later(run, until):
    def word(base):
        if still_mine(run)(base): base.execute("SELECT core_try_later(%s, %s, %s)", (run.id, run.lease, until))

    tell(run, word)


def _come_again(run, no, limits):
    """When it may go: at the time a limit names, or after a wait when somebody was busy. None: it would be refused again, or a service was asked as
    often as the Setting allows."""
    if no.status == 429 and no.more.get("until"): return datetime.datetime.fromisoformat(no.more["until"])
    if no.status != 503 or (no.why == "no_answer" and run.tries > limits["request_retries"]): return None
    return this_moment() + datetime.timedelta(seconds=FIRST_WAIT * 2 ** (run.tries - 1))
