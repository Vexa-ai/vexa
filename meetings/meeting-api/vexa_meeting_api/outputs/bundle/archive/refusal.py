"""The one way an archive is refused."""
from __future__ import annotations


class BundleRefused(Exception):
    """One refusal, one contract code, one sentence the caller reads."""

    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail

    def body(self) -> dict:
        return {"code": self.code, "detail": self.detail}
