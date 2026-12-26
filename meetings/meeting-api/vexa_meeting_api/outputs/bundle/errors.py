"""Every way an export or an import fails outside the archive itself, one class each.

A refusal of the archive (size, hash, path, schema, duplicate) is the contract's own
``BundleRefused`` with one contract code, defined in ``archive/refusal.py``.
"""
from __future__ import annotations


class ExportError(Exception):
    """An export that cannot be produced. ``detail`` is told to the caller."""

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class MeetingNotFound(ExportError):
    """No such meeting, or one the caller cannot see at all: the same answer for both."""

    def __init__(self) -> None:
        super().__init__("Meeting not found")


class NotTheOwner(ExportError):
    """The caller sees the meeting through a share or a workspace. That view is not the whole
    meeting, so it is not theirs to export."""


class MeetingStillLive(ExportError):
    """A bot is still in the meeting: there is no finished meeting to export yet."""


class MediaNotCarried(ExportError):
    """A recording holds a media type or format this bundle version cannot carry."""


class NoPlayableMaster(ExportError):
    """A recording has no master to put in the bundle."""


class MasterUnreadable(ExportError):
    """A master could not be read from storage. Refused: never a bundle missing a part."""


class ImportFailed(RuntimeError):
    """The archive was valid and the meeting could not be written: the row could not be created,
    or the transcript could not be completed on it. Nothing of the import is left behind."""
