"""The default-credential route (credential-broker.v1 `/api/internal/default-credential`).

The meetings side marks, per owner and per platform, which saved account is that owner's default: ``set`` writes it, ``clear``
removes it, ``read`` returns the owner's defaults. They are kept in the record ``default/bots``; where a deployment lets other
service roles keep defaults too, each role has its own record and sees only that. The broker does not check that the id names a stored account: the caller owns that meaning, and treats a default that names nothing usable as none. Every
action is audited as ``default.<action>``.
"""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Request

from ..broker import Broker
from ..store import Record
from .bodies import DefaultCredentialBody
from .door import DEFAULT, ROLE


def record_path(role: str) -> str:
    return "default/" + role


RECORD = record_path(ROLE)


def build(b: Broker, roles=frozenset({ROLE})) -> APIRouter:
    router = APIRouter()

    def read(record: str) -> tuple[dict, Optional[Record]]:
        stored = b.get(record)
        return dict((stored.data.get("defaults") or {}) if stored else {}), stored

    @router.post(DEFAULT)
    def default_credential(request: Request, body: DefaultCredentialBody):
        """The default account of an owner on a platform: set · clear · read."""
        who = b.identity(request, set(roles))
        record = record_path(who["role"])
        action = "default." + body.action
        operation = uuid.uuid4().hex
        with b.lock:
            b.audit(who, record, action, "requested", operation=operation)
            defaults, stored = read(record)
            mine = dict(defaults.get(body.owner) or {})
            if body.action == "set":
                mine[body.provider] = body.id
            elif body.action == "clear" and (body.if_id is None or mine.get(body.provider) == body.if_id):
                mine.pop(body.provider, None)
            if body.action != "read":
                if mine:
                    defaults[body.owner] = mine
                else:
                    defaults.pop(body.owner, None)
                # CAS on the version just read: a writer racing the lock is refused, not merged.
                b.put(record, {"defaults": defaults}, cas=stored.version if stored else 0)
            b.audit(who, record, action, "success", operation=operation)
            return {"owner": body.owner, "defaults": mine}

    return router
