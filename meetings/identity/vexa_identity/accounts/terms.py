"""Which versions of the operator's terms an account accepted, and when. The first time stays: accepting a version again
changes nothing. The text of the terms, and asking for them, are the operator's own site's.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

#: In the account's data: ``{version: the instant it was accepted}``.
KEY = "terms_accepted"
#: A version is a short name, such as a date.
VERSION = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$"
#: More than an operator publishes; it bounds what one account's row can hold.
MOST_VERSIONS = 100


class TermsAccepted(BaseModel):
    """What the operator's site sends once the person has accepted. The instant is this service's own clock."""

    version: str = Field(pattern=VERSION)

    model_config = {"extra": "forbid"}


class TooManyVersions(ValueError):
    """The account's row holds as many versions as it may."""


def is_version(text: str) -> bool:
    return re.fullmatch(VERSION, text) is not None


def accepted_at(data: Any, version: str) -> Optional[str]:
    """When the account accepted this version, or None."""
    kept = data.get(KEY) if isinstance(data, dict) else None
    at = kept.get(version) if isinstance(kept, dict) else None
    return at if isinstance(at, str) and at else None


def with_accepted(data: Any, version: str, now: datetime) -> dict:
    """The account's data with this version accepted now, or as it is when it was accepted before."""
    data = data if isinstance(data, dict) else {}
    if accepted_at(data, version):
        return data
    kept = data.get(KEY) if isinstance(data.get(KEY), dict) else {}
    if len(kept) >= MOST_VERSIONS:
        raise TooManyVersions(version)
    return {**data, KEY: {**kept, version: now.isoformat()}}
