"""Every way a bot's profile is refused on its way in or out."""
from __future__ import annotations

from typing import Any, Optional


class InvalidSessionProfile(ValueError):
    """A body that is not a set of session-profile files. The message names the path and the reason,
    never the bytes."""


class ProfileRefused(Exception):
    """A restore or write-back refused by a rule. ``status`` and ``detail`` are the HTTP answer;
    ``reason`` and ``fields`` are what the log line carries, and without a reason there is no line."""

    def __init__(self, status: int, detail: Any, *, reason: Optional[str] = None, **fields: Any):
        super().__init__(str(detail))
        self.status = status
        self.detail = detail
        self.reason = reason
        self.fields = fields


class ProfileStoreFailed(Exception):
    """The store did not take the write. ``written`` of ``of`` files reached it before it failed."""

    def __init__(self, *, written: int, of: int, cause: BaseException):
        super().__init__(f"{written} of {of} files stored: {type(cause).__name__}")
        self.written = written
        self.of = of
        self.cause = cause


class AccountRefused(Exception):
    """A bot account that cannot be read or written now. ``status`` and ``detail`` are the HTTP answer."""

    def __init__(self, status: int, detail: Any):
        super().__init__(str(detail))
        self.status = status
        self.detail = detail
