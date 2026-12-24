"""Why the door closes a socket: a code and a fixed word. Any of them but the bridge's own two final codes makes the
videobridge try again, at the latest after 30 seconds, so a meeting asked for later still gets its sound."""
from __future__ import annotations


class Refused(Exception):
    code: int
    word: str


class NotProven(Refused):
    """An unknown server, or a wrong secret: never said which."""
    code, word = 4401, "not_authorized"


class NotExpected(Refused):
    """No meeting waits for this room, or it is over."""
    code, word = 4404, "no_meeting"


class NotReadable(Refused):
    """A message this door cannot read."""
    code, word = 4400, "bad_message"


class TooLarge(Refused):
    code, word = 4413, "message_too_large"


class TooFast(Refused):
    """More messages than the operator's limit allows (off by default)."""
    code, word = 4429, "rate_limited"
