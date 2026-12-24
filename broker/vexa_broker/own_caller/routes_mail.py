"""The outbound-mail credential route (credential-broker.v1 `/api/internal/mail/smtp-credential`, role `sensors`).

Each install configures its own outbound mail (host, port, user and From) in the deployment's environment, and the relay password
is kept here, named by reference (`VEXA_MAIL_SMTP_PASSWORD_REF=broker:mail/<name>`). The operator stores it once with
`python -m vexa_broker.own_caller.mail_secret put <name>` (the value on stdin, never an argument).

The deployment's one mail sender reads it with the broker key it holds for calendar changes, the `sensors` role key: that key opens
the calendar changes a person granted, the mail password, and the role's own default credentials.

Bounds: only the `sensors` role reaches it, it carries no X-Vexa-Identity (no person is in the loop), and it reads
``service/mail/<name>`` and no other path: the name is one lowercase segment, so it cannot name a person's connection, a Git
credential or a bot profile. Every read is audited as ``mail.smtp_credential`` with the name, never the value.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Request

from .broker import Broker
from .models import MailCredentialBody

OWNER = "mail"


def record_path(name: str) -> str:
    return "service/mail/" + name


def build(b: Broker) -> APIRouter:
    router = APIRouter()

    @router.post("/api/internal/mail/smtp-credential")
    def smtp_credential(request: Request, body: MailCredentialBody):
        who = b.identity(request, {"sensors"})
        operation = uuid.uuid4().hex
        with b.lock:
            b.audit(who, body.name, "mail.smtp_credential", "requested", operation=operation)
            record = b.get(record_path(body.name), owner=OWNER)
            value = (record.data.get("value") if record else "") or ""
            if record is None or not value:
                b.audit(who, body.name, "mail.smtp_credential", "missing", operation=operation)
                raise HTTPException(404, "No mail credential is stored under this name")
            b.audit(who, body.name, "mail.smtp_credential", "success", operation=operation,
                    version=record.version)
        return {"name": body.name, "value": value}

    return router
