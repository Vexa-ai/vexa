"""Why a recording cannot be written, deleted or made seekable, one class each."""
from __future__ import annotations


class MeetingNotTerminal(Exception):
    """The recording exists, and its meeting may still produce more of it."""

    def __init__(self) -> None:
        super().__init__("Recording can only be deleted after the meeting lifecycle is terminal")


class MeetingErased(Exception):
    """A write to a meeting's recordings was refused under the row lock: the meeting is gone, or
    its transcript and recordings are deleted or being deleted."""


class ObjectsLeft(Exception):
    """A delete was carried out and the store still lists objects it was for. The message counts them and
    names none: a key holds the account's number and the session."""

    def __init__(self, count: int) -> None:
        super().__init__(f"{count} stored file(s) are still there after the delete; ask again to delete the rest")
        self.count = count


class StorageUnavailable(Exception):
    """The object store did not answer whether an object is there (a refusal, throttling or a fault of its
    own): nothing is known of the object, and asking again later may answer."""


class MediaMetadataFault(RuntimeError):
    """A WebM master could not be made seekable.

    ``source`` is the tool: ``ffmpeg`` or ``ffprobe``. ``kind`` is what went wrong:
    ``unavailable``, ``timeout``, ``failed`` or ``invalid_duration``. Carries no tool output and
    no recording content."""

    def __init__(self, source: str, kind: str) -> None:
        super().__init__(f"Recording metadata finalization failed ({source}: {kind})")
        self.source = source
        self.kind = kind


class SessionNotFound(Exception):
    """The upload's ``session_uid`` matches no MeetingSession AND it is the final chunk → 404."""


class RecordingDeleted(Exception):
    """The chunk's recording is being deleted, or was deleted after the chunk looked it up, or somebody was
    silenced in it."""


class InvalidSignalTape(Exception):
    """A tape upload named a part or format we do not accept → 422 (never a silent store)."""


class SignalTapeWithdrawn(Exception):
    """The meeting said no and its tape was withdrawn: no part of it is stored any more → 410."""


class RecordingNotStarted(Exception):
    """The session has no recording yet: its first audio chunk creates it. The bot retries."""
