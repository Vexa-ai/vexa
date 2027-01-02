"""Something broke in our own code; and the one line in the log for each request."""

import json
import re
import sys
import time

from core.api.request.refusal import Refusal

A_WORD = re.compile(r"[a-z_]{1,40}")


def say_fault(part: str, error: BaseException | None, request: str | None) -> None:
    """One line in the log: which part, what sort, which request. Never the text of the error: it may hold what a person wrote.
    Of a Refusal it says what the database or a service had said before it."""
    if isinstance(error, Refusal) and error.__cause__: error = error.__cause__
    _line(fault=part, sort=type(error).__name__, code=getattr(error, "sqlstate", None), request=request)


def say_no(part: str, status: int, word: str | None) -> None:
    """Another program or a service said no, and this is its own word for it. Only a short word of letters: a longer text may hold what a person wrote."""
    _line(fault=part, sort="said_no", status=status, code=word if isinstance(word, str) and A_WORD.fullmatch(word) else None)


def say_request(name: str, status: int, ms: float, request: str) -> None:
    """`name` is that of the function that answered. A path would hold ids."""
    _line(name=name, status=status, ms=round(ms, 1), request=request)


def say_numbers(what: str, request: str, **numbers: int) -> None:
    """Why a limit said no, in numbers. Never whose it was."""
    _line(limit=what, request=request, **numbers)


def _line(**what):
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    sys.stdout.write(json.dumps({"at": at, **what}, separators=(",", ":")) + "\n")
    sys.stdout.flush()
