"""The request bodies of the bot-account door (credential-broker.v1 `BotAccountRequest`, `DefaultCredentialRequest`,
`LiveKitServerRequest`)."""
from __future__ import annotations

import base64
import binascii
from typing import Annotated, Literal, Optional

from pydantic import Field, field_validator, model_validator

from ..models import Strict

DEFAULT_OWNER = r"^[a-z][a-z0-9_-]{0,31}(:[A-Za-z0-9_-]{1,64})?$"
DEFAULT_PROVIDER = r"^[a-z][a-z0-9_-]{0,31}$"
DEFAULT_ID = r"^[A-Za-z0-9_-]{1,128}$"


class DefaultCredentialBody(Strict):
    """The default account of one owner on one platform (defaults.py)."""
    action: Literal["set", "clear", "read"]
    owner: str = Field(pattern=DEFAULT_OWNER)
    provider: Optional[str] = Field(default=None, pattern=DEFAULT_PROVIDER)
    id: Optional[str] = Field(default=None, pattern=DEFAULT_ID)
    #: clear only: remove the default only while it is this id (a compare-and-clear under the broker's lock).
    if_id: Optional[str] = Field(default=None, pattern=DEFAULT_ID)

    @model_validator(mode="after")
    def _fields_for_action(self):
        if self.if_id is not None and self.action != "clear":
            raise ValueError("if_id is for clear only")
        if self.action in ("set", "clear") and self.provider is None:
            raise ValueError("set and clear need a provider")
        if (self.action == "set") != (self.id is not None):
            raise ValueError("set needs an id, and only set takes one")
        return self


class LiveKitServerBody(Strict):
    """credential-broker.v1 `LiveKitServerRequest`: a person's own LiveKit server (livekit.py)."""
    action: Literal["save", "read", "delete", "listen"]
    owner: str = Field(pattern=r"^user:[0-9]{1,20}$")
    url: Optional[str] = Field(default=None, pattern=r"^wss://[^\s@?#]{1,500}$")
    api_key: Optional[str] = Field(default=None, pattern=r"^[!-~]{1,128}$")
    api_secret: Optional[str] = Field(default=None, pattern=r"^[!-~]{16,512}$")
    room: Optional[str] = Field(default=None, pattern=r"^[^\x00-\x1f\x7f]{1,256}$")
    ttl_sec: Optional[int] = Field(default=None, ge=60, le=90000)

    @model_validator(mode="after")
    def _fields_for_action(self):
        saved = (self.url, self.api_key, self.api_secret)
        asked = (self.room, self.ttl_sec)
        wanted = {"save": saved, "listen": asked}.get(self.action, ())
        if any(value is None for value in wanted):
            raise ValueError("this action needs more fields")
        if any(value is not None for value in (*saved, *asked) if value not in wanted):
            raise ValueError("a field of another action")
        return self


BOT_ACCOUNT_ID = r"^[a-f0-9]{32}$"
BOT_ACCOUNT_OWNER = r"^(user:[0-9]{1,20}|company)$"


class BotAccountFile(Strict):
    """One session-profile.v1 file, its bytes base64. A path is relative and never climbs out."""
    path: str = Field(min_length=1, max_length=512)
    data: str = Field(max_length=33554432)

    @field_validator("path")
    @classmethod
    def _relative(cls, value: str) -> str:
        if value.startswith("/") or "\\" in value or "\0" in value or ".." in value.split("/"):
            raise ValueError("profile path must be relative")
        return value

    @field_validator("data")
    @classmethod
    def _base64(cls, value: str) -> str:
        try:
            base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("profile data must be base64") from None
        return value


class BotAccountSpec(Strict):
    owner: str = Field(pattern=BOT_ACCOUNT_OWNER)
    platform: Literal["google", "microsoft", "zoom"]
    display_name: str = Field(min_length=1, max_length=120)
    created_by: str = Field(pattern=r"^user:[0-9]{1,20}$")


class BotAccountBody(Strict):
    action: Literal["list", "get", "put", "state", "delete"]
    id: Optional[str] = Field(default=None, pattern=BOT_ACCOUNT_ID)
    owners: Optional[list[Annotated[str, Field(pattern=BOT_ACCOUNT_OWNER)]]] = Field(default=None, max_length=64)
    account: Optional[BotAccountSpec] = None
    files: Optional[list[BotAccountFile]] = Field(default=None, max_length=128)
    state: Optional[Literal["ok", "signed_out"]] = None
    #: put only, a bot's write-back: store only while the account is ``ok`` and its ``verified_at`` is
    #: still this one (the sign-in the bot started from), and keep that ``verified_at``.
    if_verified_at: Optional[str] = Field(default=None, min_length=1, max_length=64)

    @model_validator(mode="after")
    def _fields_for_action(self):
        if self.action == "list":
            if self.owners is None:
                raise ValueError("list needs owners")
        elif self.id is None:
            raise ValueError("this action needs an id")
        if self.action == "put" and (self.account is None or self.files is None):
            raise ValueError("put needs account and files")
        if self.action == "state" and self.state is None:
            raise ValueError("state needs state")
        if self.if_verified_at is not None and self.action != "put":
            raise ValueError("if_verified_at is for put only")
        return self
