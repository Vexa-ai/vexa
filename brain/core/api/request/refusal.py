"""A refusal in words, and its HTTP code."""

import json
import math
import random
import time
from datetime import datetime, timezone

from shared import postgres

# Every reason there is, by the status it goes with. A program reads them, so a word that is not here is put here first. Where one status has several
# lines, the later ones are about signing in, then about an install, then about a Connection.
WORDS = {
    400: "invalid too_many other_place bad_address not_public",
    401: "sign_in",
    403: "not_allowed not_yours sign_in_again begun_by_code not_here not_from_here not_pressed not_ours start_again said_no"
         " not_let_in not_by_link not_by_this_service address_not_confirmed not_signed",
    404: "not_found no_session no_such_service no_such_code",
    405: "not_this_way",
    409: "changed taken ended over refused ambiguous which_group last_keeper last_way another_kind under_way not_there does_not_fit request_reused"
         " already_done alike already_approved no_limit_set changed_since in_the_way not_only_these"
         " connect_first personal inference_disabled old_job duplicate_request bad_model budget_exceeded usage_limit full_today no_payer",
    410: "not_kept erased used_or_late too_late",
    413: "too_big",
    422: "could_not_work not_safe",
    429: "limit too_often",
    500: "fault",
    503: "busy away full no_answer another_runs provider_refused bad_model_response",
}
STATUS = {word: status for status, words in WORDS.items() for word in words.split()}


class Refusal(Exception):
    """`why` is one of the words above, for programs; `say` a sentence for a person; `more` what helps to go on, such as `rev` or `until`."""
    again = 1                   # after so many seconds it may go: for the header of 429 and 503

    def __init__(self, status: int, why: str, say: str = "", **more):
        super().__init__(why)
        self.status, self.why, self.say, self.more = status, why, say, more

    def answer(self) -> dict:
        return {"reason": self.why, "error": self.say or self.why.replace("_", " "), **self.more}


# What a code of the database means, when it says nothing more exact. The codes stand in core/sql/README.md.
REASON = {
    "42501": ("not_found", "There is no such thing, or it is not yours to see."),
    "23503": ("not_found", "There is no such thing, or it is not yours to see."),
    "25006": ("not_allowed", "You may only look here."),
    "VX004": ("not_allowed", "You may see this, but not do that with it."),
    "VX007": ("sign_in", "Sign in."),
    "23514": ("refused", "This does not fit what is there now."),
    "23505": ("taken", "It is taken already."),
    "VX001": ("limit", "A limit is reached."),
    "VX006": ("which_group", "You are in several Groups: say which."),
    "54000": ("too_big", "This is too much at once."),
}
INVALID = ("invalid", "This is not in the right form.")
BUSY = ("busy", "Too much is going on. Ask again in a moment.")
AWAY = ("away", "The Brain cannot reach its records just now. Ask again in a moment.")
FULL = ("full", "The Brain is full and takes nothing new; reading goes on.")
FULL_KEPT = 300             # seconds after the last time it was heard. The process that leads hears it every few seconds
FULL_HEARD: list[float] = []        # the first time and the last one
FAULT = ("fault", "Something went wrong on our side.")
BUSY_CODES = {"55P03", "55006", "57014", "25P03"}
AWAY_CODES = {"57P01", "57P02", "57P03"}       # PostgreSQL is stopping, or only beginning


def too_many_wait(seconds: float) -> Refusal:
    """The queue is so long. By chance up to a third is added, or all who were sent away come back in the same second."""
    again = math.ceil(min(30.0, max(1.0, seconds)) * (1 + random.random() / 3))
    no = Refusal(503, "busy", "Too much is going on. Ask again in %d second%s." % (again, "s"[:again > 1]))
    no.again = again
    return no


def from_database(error: postgres.Error) -> Refusal:
    """What the database said, in words. Somebody else's Node is "no such thing", never "not allowed"."""
    code = error.sqlstate or ""
    why, say = _reason(code)
    if why == "full": _heard_full()
    if why == "fault": return Refusal(500, why, say)

    detail = error.detail or ""
    # Our own functions say more exactly why: by the name of a constraint, or by a word in the detail.
    exact = next((word for word in (error.constraint, detail) if word in STATUS), None)
    if error.constraint == "node_rev": exact = "changed"
    why = exact or why

    # What PostgreSQL itself says names tables and values. Only a sentence of one of our own functions may reach a caller,
    # and never one about a thing that is "not there".
    ours = error.function == "exec_stmt_raise"
    if ours and STATUS[why] != 404: say = error.says or say
    more = _more(why, detail) if ours else {}
    if "right_ended" in more: say = _with_end(say, datetime.fromisoformat(more["right_ended"]))
    return Refusal(STATUS[why], why, say, **more)


def full_since() -> datetime | None:
    """Since when this process hears that the disk of the database is full. Nobody can be told by a Fact then, for that is a write too. None: it heard nothing of it for a while."""
    return datetime.fromtimestamp(FULL_HEARD[0], timezone.utc) if FULL_HEARD and time.time() - FULL_HEARD[-1] < FULL_KEPT else None


def _heard_full():
    now = time.time()
    FULL_HEARD[:] = [FULL_HEARD[0] if full_since() else now, now]


def no_right(base, node: str, status: int, why: str, say: str) -> Refusal:
    """The same for a door that finds the "no" by itself, before the database refused: whose Right to this Node ended is told when. `base`: an open write."""
    [(ended,)] = base.execute("SELECT core_right_ended(%s)", (node,))
    return Refusal(status, why, _with_end(say, ended), right_ended=ended.isoformat()) if ended else Refusal(status, why, say)


def _with_end(say, ended):
    return "%s Your Right to it ended on %s." % (say if say.endswith(".") else say + ".", ended.astimezone(timezone.utc).strftime("%Y-%m-%d at %H:%M UTC"))


def _reason(code):
    if code in REASON: return REASON[code]
    if code[:2] == "22": return INVALID
    if code == "53100": return FULL
    if code in AWAY_CODES or code[:2] == "08": return AWAY
    if code in BUSY_CODES or code[:2] in ("40", "53"): return BUSY
    return FAULT


def _more(why, detail):
    """The detail of our own functions is a word, or JSON: for an install the difference itself, else the fields to add."""
    try: found = json.loads(detail)
    except ValueError: return {}
    if why in ("changed_since", "in_the_way", "not_only_these"): return {"answer": found}
    return found if isinstance(found, dict) else {}
