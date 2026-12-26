"""The routes that use a connection (credential-broker.v1) of a caller of its own: account reads, Gmail drafts (create, reply in a
thread, update one this broker created, or one the person wrote when the call says replace_person_draft), Google Calendar changes
(create, update, cancel) and custom-service calls.

Each is audited before it acts and held to the connection policy the agent-role caller forwards (`action_policy.py`). A write (a
draft, a calendar change) is refused to a worker without a person in the loop whatever policy it forwards; only an account read may
run unattended, and only when the forwarded policy allows it.

An upstream's refusal (`ProviderError`, `ServiceError`) answers 409; an upstream that is down or answers unusably
(`UpstreamFault`) answers 502/503 through the app's handler. No route returns a stored credential.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import time
import uuid

from fastapi import APIRouter, HTTPException, Request

from ..door.refusals import ReasonedError
from ..outside.faults import UpstreamFault
from . import action_policy, providers, secret_service, service_oauth
from .broker import Broker
from .models import AccountReadBody, CalendarEventBody, CustomCallBody, GmailDraftBody, GmailDraftUpdateBody
from .refusals import refusal_reason


def build(b: Broker) -> APIRouter:
    router = APIRouter()

    @router.post("/api/connections/{cid}/read")
    def account_read(cid: str, request: Request, body: AccountReadBody):
        who = b.identity(request, {"agent", "human"}, unwatched_ok=True)
        action_policy.require_regime(who, action_policy.effective(body.policy), "/api/connections/{cid}/read")
        operation = uuid.uuid4().hex
        with b.connection_lock(cid):
            row = b.connection(who, cid)
            expected = "google_calendar" if body.action == "calendar.events" else "google_email"
            if row["provider"] != expected or row["status"] != "ready":
                raise HTTPException(409, "Matching connection is not ready")
            b.audit(who, cid, body.action, "requested", operation=operation, version=row["version"])
            try:
                value = b.must_get(cid, row["version"], owner=who["actor"])["value"]
                b.audit(who, cid, "credential.read", "retrieved", operation=operation, version=row["version"])
                value = b.refreshed(who, cid, row, value, operation)
            except (providers.ProviderError, UpstreamFault, HTTPException):
                b.audit(who, cid, body.action, "failed", operation=operation, version=row["version"])
                raise
        # Token rotation is serialized per connection; the read itself holds no lock.
        try:
            # The connected address comes from the broker's own row (Gmail's profile answer at
            # consent), never from the body: AccountReadBody forbids extra fields.
            result = providers.read_account(row["provider"], value, account=row.get("account") or "",
                                            **body.model_dump(exclude={"policy"}))
            b.audit(who, cid, body.action, "success", operation=operation, version=row["version"])
            return {"operation_id": operation, "source": row["provider"], "untrusted_content": True, **result}
        except (providers.ProviderError, UpstreamFault, HTTPException):
            b.audit(who, cid, body.action, "failed", operation=operation, version=row["version"])
            raise

    def idempotent(who, cid, request_id, kind, body, unknown):
        """The keyed fingerprint binding a retry to exact input (never storing the text), and the
        first result when this request id already ran. Raises 409 on reuse with other input, and on
        a first attempt whose outcome is unknown."""
        content = body.model_dump(exclude={"policy"})
        if content.get("replace_person_draft") is False:
            # the default is left out, so an update whose first try did not carry the flag still matches its retry
            content.pop("replace_person_draft")
        fingerprint = hmac.new(b.hmac_key, (kind + ":" + json.dumps(content, sort_keys=True)).encode(),
                               hashlib.sha256).hexdigest()
        legacy = fingerprint
        plain = ("request_id", "recipient", "subject", "body")
        if kind == "gmail.draft" and body.model_dump(exclude={"policy", *plain}, exclude_defaults=True) == {}:
            # A draft request as this broker fingerprinted it before cc, threads and attachments
            # existed: its retry still answers with the first result.
            legacy = hmac.new(b.hmac_key, json.dumps({k: content[k] for k in plain}, sort_keys=True).encode(),
                              hashlib.sha256).hexdigest()
        prior = b.sql("SELECT * FROM draft_requests WHERE id=?", (request_id,), one=True)
        if prior:
            if prior["actor"] != who["actor"] or prior["connection"] != cid or prior["fingerprint"] not in (fingerprint, legacy):
                raise HTTPException(409, "Request ID already used")
            if not prior["result"]:
                raise HTTPException(409, unknown)
            return fingerprint, json.loads(prior["result"])
        return fingerprint, None

    def credential(who, cid, row, operation, action, scope, permission, instruction):
        """The stored grant, or the permission_required answer when it lacks ``scope``."""
        value = b.must_get(cid, row["version"], owner=who["actor"])["value"]
        b.audit(who, cid, "credential.read", "retrieved", operation=operation, version=row["version"])
        b.sql("UPDATE connections SET grants=? WHERE id=?",
              (" ".join(providers.permissions(row["provider"], value.get("scope", ""))), cid))
        if scope not in value.get("scope", "").split():
            b.sql("UPDATE connections SET setup_request=? WHERE id=?", (secrets.token_urlsafe(18), cid))
            b.audit(who, cid, action, "permission_required", operation=operation)
            return None, {"status": "permission_required", "ui_action": "open_connections",
                          "permission": permission, "instruction": instruction}
        return b.refreshed(who, cid, row, value, operation), None

    def own_draft_or_asked(who: dict, cid: str, kind: str, body: GmailDraftUpdateBody) -> None:
        """An update names a draft this broker created. One it did not create is the person's own words: it is replaced only when
        the call says so explicitly (replace_person_draft: the person asked, in their own chat); the identity check already
        refused a shared session and one without a person in the loop. The PUT is in this connection's own mailbox, so another
        mailbox's id is a 404."""
        if b.sql("SELECT 1 FROM drafts WHERE draft_id=? AND actor=? AND connection=?",
                 (body.draft_id, who["actor"], cid), one=True):
            return
        if not body.replace_person_draft:
            b.audit(who, cid, kind, "refused", operation=body.request_id)
            raise HTTPException(409, "Only drafts Vexa created in this mailbox can be updated by default. "
                                     "If the person asked in this chat to replace their own draft, retry "
                                     "with replace_person_draft true; otherwise create a new draft")
        b.audit(who, cid, kind, "person_draft_replace_requested", operation=body.request_id)

    def written(who, cid, kind, body, fingerprint, write) -> dict:
        """One write at the provider under its request id: recorded before it starts, its result after. A refusal frees the id; an
        unknown outcome keeps it, so a retry never writes twice."""
        try:
            b.sql("INSERT INTO draft_requests VALUES (?,?,?,?,?)", (body.request_id, who["actor"], cid, fingerprint, ""))
        except sqlite3.IntegrityError:
            # A call with the same id on another connection reached this point first: a reuse.
            raise HTTPException(409, "Request ID already used") from None
        try:
            result = write()
        except providers.ProviderError:
            # Google refused before anything was written: the request id may be used again.
            b.sql("DELETE FROM draft_requests WHERE id=? AND result=''", (body.request_id,))
            b.audit(who, cid, kind, "refused", operation=body.request_id)
            raise
        except UpstreamFault:
            b.audit(who, cid, kind, "unknown", operation=body.request_id)
            raise
        b.sql("UPDATE draft_requests SET result=? WHERE id=?", (json.dumps(result), body.request_id))
        return result

    def draft(cid: str, request: Request, body: GmailDraftBody, *, update: bool):
        kind = "gmail.draft.update" if update else "gmail.draft"
        # A write: never for a worker without a person in the loop, whatever policy it forwards.
        who = b.identity(request, {"agent", "human"})
        policy = action_policy.effective(body.policy)
        with b.connection_lock(cid):
            row = b.connection(who, cid)
            if row["provider"] != "google_email" or row["status"] != "ready":
                raise HTTPException(409, "Gmail connection is not ready")
            fingerprint, prior = idempotent(who, cid, body.request_id, kind, body,
                                            "Draft outcome unknown; check Gmail before retrying")
            if prior is not None:
                return prior
            if update:
                own_draft_or_asked(who, cid, kind, body)
            try:
                action_policy.require_domains([body.recipient, *body.cc, *body.bcc], policy.recipient_domains,
                                              "draft_recipient_domains")
                files = action_policy.attachments(body.attachments, policy)
            except HTTPException:
                b.audit(who, cid, kind, "refused_by_policy", operation=body.request_id)
                raise
            b.audit(who, cid, kind, "requested", operation=body.request_id)
            value, answer = credential(who, cid, row, body.request_id, kind, providers.DRAFT_SCOPE, "drafts",
                                       "Use Enable drafts in Connections and approve the additional Google permission. "
                                       "No draft has been saved. Do not construct a link.")
            if answer is not None:
                return answer
            result = written(who, cid, kind, body, fingerprint, lambda: providers.create_gmail_draft(
                value, body.recipient, body.subject, body.body, cc=body.cc, bcc=body.bcc,
                thread_id=body.thread_id, in_reply_to=body.in_reply_to, attachments=files,
                draft_id=body.draft_id if update else ""))
            b.sql("INSERT OR IGNORE INTO drafts(draft_id,actor,connection,created) VALUES (?,?,?,?)",
                  (result["draft_id"], who["actor"], cid, time.time()))
            b.audit(who, cid, kind, "success", operation=body.request_id, version=row["version"])
            return result

    @router.post("/api/connections/{cid}/draft")
    def gmail_draft(cid: str, request: Request, body: GmailDraftBody):
        return draft(cid, request, body, update=False)

    @router.post("/api/connections/{cid}/draft-update")
    def gmail_draft_update(cid: str, request: Request, body: GmailDraftUpdateBody):
        return draft(cid, request, body, update=True)

    @router.post("/api/connections/{cid}/calendar-event")
    def calendar_event(cid: str, request: Request, body: CalendarEventBody):
        # A write: never for a worker without a person in the loop, whatever policy it forwards.
        who = b.identity(request, {"agent", "human"})
        policy = action_policy.effective(body.policy)
        unknown = "Calendar change outcome unknown; check your calendar before retrying"
        with b.connection_lock(cid):
            row = b.connection(who, cid)
            if row["provider"] != "google_calendar" or row["status"] != "ready":
                raise HTTPException(409, "Google Calendar connection is not ready")
            fingerprint, prior = idempotent(who, cid, body.request_id, body.action, body, unknown)
            if prior is not None:
                return prior
            create = body.action == "calendar.event.create"
            if create == bool(body.event_id):
                raise HTTPException(422, "event_id is required to update or cancel, and not accepted to create")
            try:
                action_policy.require_calendar(body.calendar_id, policy)
                action_policy.require_notify(body.notify, policy)
                action_policy.require_domains(body.attendees or [], policy.attendee_domains, "calendar_attendee_domains")
            except HTTPException:
                b.audit(who, cid, body.action, "refused_by_policy", operation=body.request_id)
                raise
            b.audit(who, cid, body.action, "requested", operation=body.request_id)
            value, answer = credential(who, cid, row, body.request_id, body.action, providers.CALENDAR_WRITE_SCOPE,
                                       "calendar_write",
                                       "Use Enable calendar changes in Connections and approve the additional Google "
                                       "permission. Nothing was changed. Do not construct a link.")
            if answer is not None:
                return answer
            fields = body.model_dump(include={"title", "start", "end", "description", "location", "attendees"})
            notified: set = set()
            result = written(who, cid, body.action, body, fingerprint, lambda: providers.write_calendar_event(
                value, body.action, body.calendar_id, event_id=body.event_id, fields=fields, notify=body.notify,
                conference=body.conference, request_key=who["actor"] + ":" + body.request_id, recipients=notified))
            b.audit(who, cid, body.action, "success", operation=body.request_id, version=row["version"])
            if body.notify:
                # Mail sent in the person's name: its own row, with how many it went to.
                b.audit(who, cid, "calendar.attendees_notified", f"sent:{len(notified)}",
                        operation=body.request_id, version=row["version"])
            return result

    def oauth_config(who: dict, cid: str, operation: str) -> dict:
        """What one call to a custom OAuth service is made with, its token refreshed when it is near expiry. Single-use refresh
        tokens require a fresh read under the connection's lock."""
        with b.connection_lock(cid):
            row = b.connection(who, cid)
            if row["status"] != "ready":
                raise HTTPException(409, "Service connection is not ready")
            value = b.must_get(cid, row["version"], owner=who["actor"])["value"]
            cfg = value["oauth_application"]
            if value.get("expires_at") is not None and value["expires_at"] <= time.time() + 30:
                if not value.get("refresh_token"):
                    raise secret_service.ServiceError("Authorization expired; reconnect")
                value = service_oauth.exchange(cfg["spec"], cfg, refresh=value["refresh_token"])
                value["oauth_application"] = cfg
                saved = b.put(cid, {"value": value}, owner=who["actor"])
                b.sql("UPDATE connections SET version=? WHERE id=?", (saved.version, cid))
                b.audit(who, cid, "credential.refresh", "stored", operation=operation, receipt_id=saved.receipt, version=saved.version)
            spec = cfg["spec"]
            return secret_service.configure(value["access_token"], spec["endpoint"], spec["header"], spec["scheme"], spec["method"])

    @router.post("/api/connections/{cid}/call")
    def call_custom(cid: str, request: Request, body: CustomCallBody):
        who = b.identity(request, {"agent", "human"})
        row = b.connection(who, cid)
        if row["provider"] != "custom_secret" or row["status"] != "ready":
            raise HTTPException(409, "Service connection is not ready")
        operation = uuid.uuid4().hex
        b.audit(who, cid, "service.call", "requested", operation=operation, version=row["version"])
        value = b.must_get(cid, row["version"], owner=who["actor"])["value"]
        b.audit(who, cid, "credential.read", "retrieved", operation=operation, version=row["version"])
        try:
            if value.get("oauth_application"):
                result = secret_service.execute(oauth_config(who, cid, operation), body.parameters, body.body)
            else:
                result = secret_service.execute(value, body.parameters, body.body)
        except secret_service.ServiceError as e:
            b.refused("service", "refused", "/api/connections/{cid}/call")
            b.audit(who, cid, "service.call", "failed", operation=operation)
            raise ReasonedError(409, str(e), refusal_reason(str(e))) from None
        except UpstreamFault:
            b.audit(who, cid, "service.call", "failed", operation=operation)
            raise
        b.audit(who, cid, "service.call", "complete", operation=operation)
        return {"operation_id": operation, **result}

    return router
