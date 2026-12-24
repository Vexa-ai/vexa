"""Why the voice-note socket refuses: each refusal is a close code and the word sent before it."""
from __future__ import annotations

CLOSE_BAD_FRAME = 4400
CLOSE_NOT_FOUND = 4404
CLOSE_CAP_REACHED = 4413
CLOSE_RATE_LIMITED = 4429


class VoiceNoteRefused(Exception):
    """`code` closes the socket; `error` is sent just before."""
    code: int
    error: str


class NoteNotFound(VoiceNoteRefused):
    """The caller has no live voice note by that id."""
    code, error = CLOSE_NOT_FOUND, "not_found"


class BadFrame(VoiceNoteRefused):
    """A binary frame is not a capture.v1 audio frame, or is longer than a second."""
    code, error = CLOSE_BAD_FRAME, "bad_frame"


class CapReached(VoiceNoteRefused):
    """The note reached its longest duration; it is ended as if the person had pressed Stop."""
    code, error = CLOSE_CAP_REACHED, "max_duration"


class RateLimited(VoiceNoteRefused):
    """Text frames arrived faster than their budget."""
    code, error = CLOSE_RATE_LIMITED, "rate_limited"
