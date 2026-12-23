"""Why a document is not used."""
from __future__ import annotations

from typing import Optional


class Refused(ValueError):
    """A document that is not used, in words written here or by the caller's validator: safe to log.
    ``why`` is the kind of refusal, so that one kind in the log does not hide another."""

    def __init__(self, why: str, detail: str = "", document: Optional[tuple] = None):
        super().__init__(f"{why}: {detail}" if detail else why)
        self.why = why
        self.document = document          # (rev, sha256) of a signed document refused, or None when none was opened


# every ``why`` this folder gives
TOO_LARGE = "too large"
NOT_JSON = "not JSON"
NOT_A_TRUSTED_KEY = "not a trusted key"
ANOTHER_SCHEMA = "another schema"
NOT_A_REVISION = "not a revision"
OLDER_REVISION = "an older revision"
ANOTHER_DOCUMENT = "another document under a used revision"
GONE = "gone from the source"
VALIDATOR_REFUSES = "the validator refuses"
VALIDATOR_ANSWERED = "the validator answered"
CANCELLED = "cancelled"
