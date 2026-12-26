"""Every way a join screenshot is refused."""
from __future__ import annotations


class ScreenshotRefused(Exception):
    """`status` and `detail` are the HTTP answer."""

    status: int
    detail: str

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class InvalidSessionUid(ScreenshotRefused):
    status = 422


class ScreenshotTooLarge(ScreenshotRefused):
    status = 413


class NotAPng(ScreenshotRefused):
    status = 415


class UnknownSession(ScreenshotRefused):
    """Also the answer to a token for another meeting, and to a meeting erased during the upload."""

    status = 404
