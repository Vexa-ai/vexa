"""The request bodies every broker route accepts (credential-broker.v1).

One pydantic model per request shape a mounted route takes, each `extra="forbid"`: a field the contract does not
name is refused before a route runs. The routes import these; `tests/test_contract_conformance.py`
holds them to the contract's request goldens.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

PROVIDER_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SetupBody(Strict):
    label: str = Field(default="Connection", min_length=1, max_length=80)
    provider: str = Field(pattern=PROVIDER_PATTERN)


class AuthorizeBody(Strict):
    """Which additional permission this consent asks for. Empty: the connection's base scopes."""
    grant: Literal["", "calendar_write"] = ""
    #: the address where they sign in, for a service where each company has one of its own (connections/own_address.py). Empty: where the Connection says
    where: str = Field(default="", max_length=253)


class CalendarChangesBody(Strict):
    """credential-broker.v1 `CalendarChangesRequest`: whose calendar, which connection, since when."""
    owner: str = Field(min_length=1, max_length=64)
    connection_id: Optional[str] = Field(default=None, max_length=64)
    cursor: Optional[str] = Field(default=None, max_length=4096)


class SensorGrantBody(Strict):
    """credential-broker.v1 `SensorGrantRequest`: the person lets flows' sensors read one calendar
    connection of theirs, for `days`."""
    connection_id: Optional[str] = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    days: int = Field(default=90, ge=1, le=90)


HOOK_ID = r"^hk_[0-9a-f]{32}$"


class HookCreateBody(Strict):
    """credential-broker.v1 `HookCreateRequest`: a person's incoming webhook. `hmac` (the sender signs the body) and `token` (a ping that
    echoes the hook's token) each take a `spec` (hook_specs.py); a secret is given, or the broker generates it and answers it once."""
    label: str = Field(min_length=1, max_length=80)
    scheme: Literal["hmac", "token"]
    secret: Optional[str] = Field(default=None, min_length=1, max_length=2000)
    spec: dict

    @field_validator("secret")
    @classmethod
    def _stripped(cls, value):
        # senders sign with the stripped secret; one with only whitespace is no secret
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("secret is empty")
        return value


class HookListBody(Strict):
    """credential-broker.v1 `HookListRequest`: whose live hooks to list (ids, labels, schemes, creation times; never a secret)."""
    owner: str = Field(min_length=1, max_length=64)


class HookEventsBody(Strict):
    """credential-broker.v1 `HookEventsRequest`: whose hook, which one, after which seq."""
    owner: str = Field(min_length=1, max_length=64)
    hook_id: str = Field(pattern=HOOK_ID)
    cursor: Optional[int] = Field(default=None, ge=0)
