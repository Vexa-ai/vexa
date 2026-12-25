"""The bot-account route (credential-broker.v1 `/api/internal/bot-account`, role `bots`, ADR-0049).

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
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Request

from .broker import Broker
from .models import BotAccountBody
from .reasons import store_unavailable
from .store import Record

INDEX = "bot-index"


def _now() -> str:
    return datetime.fromtimestamp(time.time(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def record_path(account_id: str) -> str:
    return "bot/" + account_id


def build(b: Broker) -> APIRouter:
    router = APIRouter()

    def read_index() -> tuple[dict, Optional[Record]]:
        stored = b.get(INDEX)
        accounts = dict((stored.data.get("accounts") or {}) if stored else {})
        return accounts, stored

    def write_index(accounts: dict, stored: Optional[Record]) -> None:
        # CAS on the version just read: an external writer racing the lock is refused, not merged.
        b.put(INDEX, {"accounts": accounts}, cas=stored.version if stored else 0)

    def signed_in_after(account: dict, verified_at: str) -> bool:
        """The stored profile comes from a sign-in later than ``verified_at``. The profile is written
        before the index, so after an index write that failed it is the newer of the two."""
        stored = b.get(record_path(account["id"]), owner=account["owner"])
        profile = (stored.data.get("account") or {}) if stored else {}
        return (profile.get("verified_at") or "") > verified_at

    @router.post("/api/internal/bot-account")
    def bot_account(request: Request, body: BotAccountBody):
        """meeting-api's bot-account store: list · get · put · state · delete."""
        who = b.identity(request, {"bots"})
        action = "bot.account." + body.action
        subject = body.id or INDEX
        operation = uuid.uuid4().hex
        with b.lock:
            b.audit(who, subject, action, "requested", operation=operation)
            accounts, stored_index = read_index()
            files = None
            version = 0

            if body.action == "list":
                owners = set(body.owners or ())
                result = sorted((a for a in accounts.values() if a.get("owner") in owners),
                                key=lambda a: (a.get("created_at", ""), a.get("id", "")))

            elif body.action == "get":
                account = accounts.get(body.id)
                if account is None:
                    raise HTTPException(404, "Bot account not found")
                record = b.get(record_path(body.id), owner=account["owner"])
                if record is None:
                    # The index names a profile the store does not hold: a fault, never an empty profile.
                    b.fault("store", "missing", route="/api/internal/bot-account")
                    raise store_unavailable()
                profile = record.data.get("account") or {}
                if (profile.get("updated_at") or "") > (account.get("updated_at") or ""):
                    account = {**account, **{k: profile[k] for k in ("display_name", "state", "verified_at", "updated_at")
                                             if k in profile}}
                    accounts[body.id] = account
                    write_index(accounts, stored_index)
                files = list(record.data.get("files") or [])
                version = record.version
                result = [account]

            elif body.action == "put":
                spec = body.account
                existing = accounts.get(body.id)
                if existing is not None and (existing["owner"] != spec.owner or existing["platform"] != spec.platform):
                    raise HTTPException(409, "Bot account belongs to another owner or platform")
                if body.if_verified_at is not None and (
                        existing is None or existing.get("state") != "ok"
                        or existing.get("verified_at") != body.if_verified_at):
                    # A bot's write-back from an older sign-in, or onto a signed-out account, never
                    # replaces the stored profile (ADR-0049, review C1).
                    raise HTTPException(412, "Bot account was signed in again or signed out since this bot started")
                if body.if_verified_at is not None and signed_in_after(existing, body.if_verified_at):
                    raise HTTPException(412, "Bot account was signed in again or signed out since this bot started")
                now = _now()
                account = {
                    "id": body.id, "owner": spec.owner, "platform": spec.platform,
                    "display_name": spec.display_name, "state": "ok",
                    # A sign-in stamps verified_at; a bot's write-back keeps the sign-in's.
                    "verified_at": body.if_verified_at or now,
                    "created_at": existing["created_at"] if existing else now,
                    "created_by": existing["created_by"] if existing else spec.created_by,
                    "updated_at": now,
                }
                saved = b.put(record_path(body.id),
                              {"account": account, "files": [f.model_dump() for f in body.files or []]},
                              owner=spec.owner)
                version = saved.version
                accounts[body.id] = account
                write_index(accounts, stored_index)
                result = [account]

            elif body.action == "state":
                account = accounts.get(body.id)
                if account is None:
                    raise HTTPException(404, "Bot account not found")
                now = _now()
                account = {**account, "state": body.state, "updated_at": now,
                           **({"verified_at": now} if body.state == "ok" else {})}
                accounts[body.id] = account
                write_index(accounts, stored_index)
                result = [account]

            else:  # delete — idempotent; destroys the profile even when the index lost it
                account = accounts.pop(body.id, None)
                b.remove(record_path(body.id))
                if account is not None:
                    write_index(accounts, stored_index)
                result = [account] if account is not None else []

            b.audit(who, subject, action, "success", operation=operation, version=version)
            return {"accounts": result, "files": files}

    return router
