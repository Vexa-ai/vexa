"""The bot-account route (credential-broker.v1 `/api/internal/bot-account`, role `bots`).

meeting-api keeps saved signed-in browser profiles here — a bot account is a session-profile.v1 file
set plus metadata, owned by one person (`user:<id>`) or the whole deployment (`company`) — and reads
them back to restore a bot's browser. Only the `bots` role may call it, and it carries no
X-Vexa-Identity: meeting-api acts for a bot, not for a person the gateway signed. Deciding WHO may
use which account is meeting-api's; the broker stores, lists by owner and destroys.

Storage, all under the broker's one lock:

* ``bot/<id>`` — ``{account, files}``, sealed with ``account.owner`` (every read names that owner).
* ``bot-index`` — ``{accounts: {id: BotAccount}}``, the metadata every list reads; it is the
  authority for an account's state, so a state change does not rewrite the profile. The profile is
  written first: a get that finds it written after its index entry (an index write that failed)
  puts the profile's account into the index.

A put with ``if_verified_at`` is a bot's write-back: it stores only while the account is ``ok``, its
``verified_at`` is still that value and the stored profile is from no later sign-in (412 otherwise,
nothing written), and keeps ``verified_at``,
so every bot started from one sign-in can rotate its cookies and none from an older sign-in can
overwrite a newer one.

Delete destroys every stored version of ``bot/<id>`` (`Store.delete`) and its index entry. Every
action is audited as ``bot.account.<action>``; nothing here logs a file path or a file's bytes.
"""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import NamedTuple, Optional, cast

from fastapi import APIRouter, HTTPException, Request

from ..broker import Broker
from ..door.refusals import store_unavailable
from .bodies import BotAccountBody, BotAccountSpec
from .door import ACCOUNT, ROLE

INDEX = "bot-index"


STAMP = "%Y-%m-%dT%H:%M:%SZ"


def _now() -> str:
    return datetime.fromtimestamp(time.time(), timezone.utc).strftime(STAMP)


def _signed_in_at(index: "Index", existing: Optional[dict]) -> str:
    """the verified_at of a new sign-in: now, or a second after the account's last sign-in when that is not earlier, so
    two sign-ins in one second are told apart and a bot of the first never writes over the second. The last sign-in is the
    later of the index's and the stored profile's, since the profile is written first and its index write may have failed"""
    before = (existing or {}).get("verified_at") or ""
    if existing is not None:
        stored = index.broker.get(record_path(existing["id"]), owner=existing["owner"])
        before = max(before, ((stored.data.get("account") or {}) if stored else {}).get("verified_at") or "")
    now = _now()
    if now > before:
        return now
    try:
        return (datetime.strptime(before, STAMP) + timedelta(seconds=1)).strftime(STAMP)
    except ValueError:
        return now


def record_path(account_id: str) -> str:
    return "bot/" + account_id


class Index:
    """The metadata of every account, read once for an action and written against the version it read."""

    def __init__(self, b: Broker) -> None:
        self.broker, self.stored = b, b.get(INDEX)
        self.accounts: dict = dict((self.stored.data.get("accounts") or {}) if self.stored else {})

    def named(self, account_id: str) -> dict:
        account = self.accounts.get(account_id)
        if account is None:
            raise HTTPException(404, "Bot account not found")
        return account

    def write(self) -> None:
        # an external writer racing the lock is refused, not merged
        self.broker.put(INDEX, {"accounts": self.accounts}, cas=self.stored.version if self.stored else 0)


class Did(NamedTuple):
    accounts: list
    files: Optional[list] = None
    version: int = 0


def _list(index: Index, body: BotAccountBody) -> Did:
    owners = set(body.owners or ())
    return Did(sorted((a for a in index.accounts.values() if a.get("owner") in owners),
                      key=lambda a: (a.get("created_at", ""), a.get("id", ""))))


def _get(index: Index, body: BotAccountBody) -> Did:
    b, account_id = index.broker, body.id or ""
    account = index.named(account_id)
    record = b.get(record_path(account_id), owner=account["owner"])
    if record is None:
        # The index names a profile the store does not hold: a fault, never an empty profile.
        b.fault("store", "missing", route=ACCOUNT)
        raise store_unavailable()
    profile = record.data.get("account") or {}
    if (profile.get("updated_at") or "") > (account.get("updated_at") or ""):
        account = {**account, **{k: profile[k] for k in ("display_name", "state", "verified_at", "updated_at") if k in profile}}
        index.accounts[account_id] = account
        try:
            index.write()
        except HTTPException:
            # the repair of the index waits for the next write; the reader still gets the profile it asked for
            pass
    return Did([account], list(record.data.get("files") or []), record.version)


def _signed_in_after(index: Index, account: dict, verified_at: str) -> bool:
    """The stored profile comes from a sign-in later than ``verified_at``. The profile is written
    before the index, so after an index write that failed it is the newer of the two."""
    stored = index.broker.get(record_path(account["id"]), owner=account["owner"])
    profile = (stored.data.get("account") or {}) if stored else {}
    return (profile.get("verified_at") or "") > verified_at


def _put(index: Index, body: BotAccountBody) -> Did:
    account_id, spec = body.id or "", cast(BotAccountSpec, body.account)       # both are there for a put (bodies.py)
    existing = index.accounts.get(account_id)
    if existing is not None and (existing["owner"] != spec.owner or existing["platform"] != spec.platform):
        raise HTTPException(409, "Bot account belongs to another owner or platform")
    if body.if_verified_at is not None and (
            existing is None or existing.get("state") != "ok" or existing.get("verified_at") != body.if_verified_at
            or _signed_in_after(index, existing, body.if_verified_at)):
        # A bot's write-back from an older sign-in, or onto a signed-out account, never replaces the stored profile.
        raise HTTPException(412, "Bot account was signed in again or signed out since this bot started")
    now = _now()
    account = {
        "id": account_id, "owner": spec.owner, "platform": spec.platform,
        "display_name": spec.display_name, "state": "ok",
        # A sign-in stamps verified_at; a bot's write-back keeps the sign-in's.
        "verified_at": body.if_verified_at or _signed_in_at(index, existing),
        "created_at": existing["created_at"] if existing else now,
        "created_by": existing["created_by"] if existing else spec.created_by,
        "updated_at": now,
    }
    saved = index.broker.put(record_path(account_id), {"account": account, "files": [f.model_dump() for f in body.files or []]},
                             owner=spec.owner)
    index.accounts[account_id] = account
    index.write()
    return Did([account], version=saved.version)


def _state(index: Index, body: BotAccountBody) -> Did:
    account, now = index.named(body.id or ""), _now()
    account = {**account, "state": body.state, "updated_at": now, **({"verified_at": _signed_in_at(index, account)} if body.state == "ok" else {})}
    index.accounts[body.id] = account
    index.write()
    return Did([account])


def _delete(index: Index, body: BotAccountBody) -> Did:
    """The same answer twice; it destroys the profile even when the index lost it."""
    account = index.accounts.pop(body.id, None)
    index.broker.remove(record_path(body.id or ""))
    if account is None:
        return Did([])
    index.write()
    return Did([account])


ACTIONS = {"list": _list, "get": _get, "put": _put, "state": _state, "delete": _delete}


def build(b: Broker) -> APIRouter:
    router = APIRouter()

    @router.post(ACCOUNT)
    def bot_account(request: Request, body: BotAccountBody):
        """meeting-api's bot-account store: list · get · put · state · delete."""
        who = b.identity(request, {ROLE})
        action, subject, operation = "bot.account." + body.action, body.id or INDEX, uuid.uuid4().hex
        with b.lock:
            b.audit(who, subject, action, "requested", operation=operation)
            did = ACTIONS[body.action](Index(b), body)
            b.audit(who, subject, action, "success", operation=operation, version=did.version)
            return {"accounts": did.accounts, "files": did.files}

    return router
