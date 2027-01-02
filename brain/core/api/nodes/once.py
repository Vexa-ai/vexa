"""A request that is sent twice is done once, and answered twice. And a write that met another one is begun again."""

import hashlib
import json
import random
import re
import time

from core.api.nodes.asked import refuse
from core.api.request.refusal import Refusal
from core.api.request.transaction import as_caller

NUMBER = re.compile(r"[A-Za-z0-9._:-]{8,128}")
MET = ("40001", "40P01")    # another write came between, or the two waited for each other
TURNS = 5                   # whoever met others so often hears it, and does not wait for the end of the request


def once(caller, do, request=None, sent=None):
    """* do(base, turn) -> a list of answers, in one write. -> {"results": that list, "again"?: True}. With the number of a request it is done once: the answer is kept with
    it, and whoever sends the same again gets that one, with `again`. When it met another write it is begun again after a short wait, at most TURNS times; turn is 0 the first
    time. So do does nothing outside the database."""
    for turn in range(TURNS):
        try:
            with as_caller(caller) as base:
                before = answered(base, request, sent) if request else None
                if before is not None:
                    return {"results": before, "again": True}
                results = do(base, turn)
                if request:
                    _keep(base, request, sent, results)
            return {"results": results}
        except _Again:
            pass        # it is begun again, and after the last turn whoever asked hears «busy»
        except Refusal as refusal:
            if getattr(refusal.__cause__, "sqlstate", None) not in MET:
                raise
        time.sleep(random.uniform(0.005, 0.02 * (turn + 1)))
    raise Refusal(503, "busy", "Others are writing the same just now. Ask again in a moment.")


def number_of(request, try_only=False):
    """The number of a request, as the caller gave it, or None."""
    if request is None:
        return None
    if not isinstance(request, str) or not NUMBER.fullmatch(request):
        raise refuse("the number of a request is 8 to 128 of A-Z a-z 0-9 . _ : -")
    if try_only:
        raise refuse("a trial keeps nothing, so it has no number")
    return request


def hash_of(asked):
    """What a number stands for: the same number with anything else is refused."""
    return hashlib.sha256(json.dumps(asked, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def answered(base, request, sent):
    """The answer this very request was given before. None: it was not done yet."""
    [(kept,)] = base.execute("SELECT core_answer_of(%s)", (request,))
    if kept is None:
        return None
    if kept["ops"] != sent:
        raise Refusal(409, "request_reused", "This number was sent before with something else.")
    return kept["answer"]


def _keep(base, request, sent, answer):
    """Keeps the answer, last of all. When the same request was done beside this one, this one is begun again and finds that answer."""
    try:
        base.execute("SELECT core_save_answer(%s, %s, %s::jsonb)", (request, sent, json.dumps(answer)))
    except Refusal as refusal:
        if refusal.why == "taken":
            raise _Again from refusal
        raise


class _Again(Exception):
    """Begin this write anew."""
