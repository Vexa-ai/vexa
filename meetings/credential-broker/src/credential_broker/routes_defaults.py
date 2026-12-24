"""The default-credential route (credential-broker.v1 `/api/internal/default-credential`).

A service role that keeps credentials here may mark, per owner and per provider, which credential id is that owner's default:
``set`` writes it, ``clear`` removes it, ``read`` returns the owner's defaults. Each role has its own map and sees only its own
(the record ``default/<role>``), so no role can read or move another's. The broker does not check that the id names a stored
credential or what a default is for: the calling service owns that meaning, and treats a default that names nothing usable as
none. Service roles only: the person-facing roles (agent, human) are refused. Every action is audited as
``default.<action>``.
"""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Request

from .broker import Broker
from .models import DefaultCredentialBody
from .store import Record

PERSON_ROLES = {"agent", "human"}


def record_path(role: str) -> str:
    return "default/" + role


def build(b: Broker) -> APIRouter:
    router = APIRouter()

    def read(role: str) -> tuple[dict, Optional[Record]]:
        stored = b.get(record_path(role))
        return dict((stored.data.get("defaults") or {}) if stored else {}), stored

    @router.post("/api/internal/default-credential")
    def default_credential(request: Request, body: DefaultCredentialBody):
        """A service role's default credential per owner and provider: set · clear · read."""
        who = b.identity(request, set(b.settings.key_files) - PERSON_ROLES)
        role = who["role"]
        action = "default." + body.action
        operation = uuid.uuid4().hex
        with b.lock:
            b.audit(who, record_path(role), action, "requested", operation=operation)
            defaults, stored = read(role)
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
                b.put(record_path(role), {"defaults": defaults}, cas=stored.version if stored else 0)
            b.audit(who, record_path(role), action, "success", operation=operation)
            return {"owner": body.owner, "defaults": mine}

    return router
