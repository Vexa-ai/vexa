"""The setup routes (credential-broker.v1) of a caller of its own: how a person's connection comes to hold a credential.

* The agent and human roles ask for a setup, ask again, prepare a custom service, and read and save the person's own narrower
  connection-policy setting (`/api/preferences`).
* The human role alone saves a secret or an OAuth application, and gives consent (authorize and the Google callback).

The list of a person's connections, disconnect and delete are the shared ones (`../connect/accounts.py`).

No route returns a stored credential. Errors are fixed sentences and never echo input.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from typing import Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError

from ..connect import accounts, consent
from ..door.refusals import ReasonedError
from ..models import AuthorizeBody
from . import connection_setup, providers, secret_service, service_oauth, setup_schema
from .broker import Broker, credential_hosts, host_of
from .models import ActionPreferences, CustomSecretBody, OAuthApplicationBody, PreparedSetupBody, SetupBody
from .refusals import refusal_reason

#: An unfinished setup given up for another. Asked only of rows `consent.live_pending` just gave, under the same lock.
DROP = "UPDATE connections SET status='deleted' WHERE id=? AND actor=? AND status='awaiting_user'"

#: Where this deployment's callers bring the answer of a sign-in: their servers ask by this address, so it keeps its name.
CALLBACK = "/api/auth/callback/google"
#: The shared routes of `../connect/accounts.py` this deployment serves as they are.
SHARED = ("/api/connections/{cid}/disconnect", "/api/connections/{cid}/delete")


def _normalised(spec: dict) -> dict:
    """A stored proposal in today's shape, so a key added since (``prefix``) does not read as a change."""
    if not spec:
        return {}
    try:
        return setup_schema.SetupSpec.model_validate(spec).model_dump()
    except ValidationError:
        return spec


def custom_config(value: str, spec: dict, body: CustomSecretBody) -> tuple:
    """(what is stored for a custom service, the hosts it is sent to, space-separated), from the prepared setup when there is one,
    else from the form itself."""
    if not spec:
        config = secret_service.configure(value, body.endpoint, body.header, body.scheme, body.method)
        return config, (urlsplit(body.endpoint).hostname or "").lower() if body.endpoint else ""
    spec = connection_setup.validate(spec)
    required = {f["name"] for f in spec["fields"]}
    if set(body.fields) != required or any(not v.strip() or len(v) > 2000 for v in body.fields.values()):
        raise secret_service.ServiceError("Fill all requested connection fields")
    config = secret_service.configure(value, spec["endpoint"], spec["header"], spec["scheme"], spec["method"], spec.get("prefix", ""))
    for place in ("query", "body"):
        config["fixed_" + place] = {f["name"]: body.fields[f["name"]] for f in spec["fields"] if f["location"] == place}
    if spec["scheme"] == "telegram" and "chat_id" in body.fields and \
            not re.fullmatch(r"-?[0-9]+|@[A-Za-z0-9_]{5,}", body.fields["chat_id"]):
        raise secret_service.ServiceError("Enter the Telegram chat ID or channel username; do not use an email address")
    return config, " ".join(credential_hosts(spec))


def build(b: Broker) -> APIRouter:
    router = APIRouter()

    def supersede(who: dict, keep: str, spec: dict, label: str) -> None:
        """A prepared setup replaces the person's other unfinished setups for the same service: same
        destination host, same name, or — from this same session — one whose proposal was never
        accepted. Only unfinished rows match (`consent.PENDING`): nothing stored is ever removed."""
        host = host_of(spec.get("endpoint", ""))
        for row in consent.live_pending(b, who["actor"], "custom_secret"):
            if row["id"] == keep:
                continue
            previous = json.loads(row["setup_spec"] or "{}")
            if (host and host_of(previous.get("endpoint", "")) == host) or consent.same_label(row["label"], label) or \
                    (not previous and row["session"] == who["session"]):
                b.sql(DROP, (row["id"], who["actor"]))
                b.sql("DELETE FROM oauth_states WHERE connection=?", (row["id"],))
                b.audit(who, row["id"], "setup.prepare", "superseded")

    @router.get("/api/preferences")
    def preferences_read(request: Request):
        # A background routine reads it too: the agent-role caller narrows every action with it.
        who = b.identity(request, {"agent", "human"}, unwatched_ok=True)
        row = b.sql("SELECT value FROM preferences WHERE actor=?", (who["actor"],), one=True)
        return ActionPreferences.model_validate(json.loads(row["value"]) if row else {}).model_dump(exclude_none=True)

    @router.post("/api/preferences")
    def preferences_write(request: Request, body: ActionPreferences):
        who = b.identity(request, {"agent", "human"})
        if who.get("delegated"):
            # The person's own word: no worker saves it, even one whose person is in the chat.
            b.audit(who, "", "preferences.write", "refused")
            raise HTTPException(403, "Only the person can change their own setting")
        b.audit(who, "", "preferences.write", "requested")
        value = body.model_dump(exclude_none=True)
        b.sql("INSERT INTO preferences(actor,value,updated) VALUES (?,?,?) ON CONFLICT(actor) DO UPDATE SET"
              " value=excluded.value, updated=excluded.updated", (who["actor"], json.dumps(value), time.time()))
        b.audit(who, "", "preferences.write", "stored")
        return value

    @router.post("/api/setup")
    def setup(request: Request, body: SetupBody):
        who = b.identity(request, {"agent", "human"})
        return consent.set_up(b, who, body.provider, body.label)

    @router.post("/api/connections/{cid}/request")
    def request_setup(cid: str, request: Request):
        who = b.identity(request, {"agent", "human"})
        row = b.connection(who, cid)
        if row["status"] in {"ready", "awaiting_user"}:
            b.audit(who, cid, "setup.request", "requested")
            b.sql("UPDATE connections SET setup_request=?,touched=? WHERE id=? AND actor=? AND status!='deleted'",
                  (uuid.uuid4().hex, time.time(), cid, who["actor"]))
        return {"connection_id": cid, "status": row["status"]}

    @router.post("/api/connections/{cid}/prepare")
    def prepare(cid: str, request: Request, body: PreparedSetupBody):
        who = b.identity(request, {"agent", "human"})
        row = b.connection(who, cid)
        if row["provider"] != "custom_secret":
            raise HTTPException(409, "Only custom service setup can be prepared")
        previous = json.loads(row["setup_spec"] or "{}")
        if previous.get("oauth") and not body.setup.get("oauth"):
            raise HTTPException(409, "This connection uses OAuth. Preserve its OAuth definition; create a separate connection for an API token.")
        try:
            spec = connection_setup.validate(body.setup)
        except ValidationError as e:
            # NAME THE FIELD. "Invalid setup" alone sent an agent guessing which of its keys was
            # wrong; the sentence names each one and never echoes a value.
            raise HTTPException(422, "Invalid setup specification: " + setup_schema.describe(e)) from None
        except (ValueError, secret_service.ServiceError) as e:
            # Both raise only fixed sentences of this package's own (connection_setup, secret_service).
            raise HTTPException(422, f"Invalid setup specification: {e}") from None
        with b.connection_lock(cid), b.lock:
            current = b.connection(who, cid)
            previous = json.loads(current["setup_spec"] or "{}")
            if previous.get("oauth") and not spec.get("oauth"):
                raise HTTPException(409, "This connection uses OAuth. Preserve its OAuth definition.")
            supersede(who, cid, spec, current["label"])
            if _normalised(previous) == spec:
                b.sql("UPDATE connections SET touched=? WHERE id=?", (time.time(), cid))
                return {"connection_id": cid, "status": current["status"], "setup": spec}
            b.audit(who, cid, "setup.prepare", "proposed")
            b.sql("UPDATE connections SET setup_spec=?,setup_request=?,oauth_app_version=0,touched=? WHERE id=?",
                  (json.dumps(spec), uuid.uuid4().hex, time.time(), cid))
            b.sql("DELETE FROM oauth_states WHERE connection=?", (cid,))
        return {"connection_id": cid, "status": row["status"], "setup": spec}

    def require_confirmation(row: dict, hosts: list, confirmed: set) -> None:
        """The first human save that sends a credential to a host must name that host back —
        every such host: for OAuth both the token endpoint and the service endpoint.

        A prepared setup can come from the agent, and the agent reads third-party text. The
        terminal shows each destination host as a dominant element of the form and asks the person
        to type it; the broker refuses the save without it, so a UI defect cannot skip it.
        ``approved_host`` holds the hosts last approved, space-separated."""
        approved = set((row.get("approved_host") or "").split())
        typed = {c.strip().lower() for c in confirmed if c}
        if any(h not in approved and h not in typed for h in hosts):
            raise HTTPException(409, "Confirm the destination host before saving")

    def saved_value(who: dict, cid: str, row: dict, spec: dict, body: CustomSecretBody) -> str:
        """The secret already saved, kept by a save that changes nothing about where or how it is sent."""
        saved = b.must_get(cid, row["version"], owner=who["actor"])["value"]
        b.audit(who, cid, "credential.read", "retrieved", version=row["version"])
        proposed = spec or {"endpoint": body.endpoint, "header": body.header, "scheme": body.scheme, "method": body.method}
        if any((saved.get(k) or "") != (proposed.get(k) or "") for k in ("endpoint", "header", "scheme", "method", "prefix")):
            raise HTTPException(409, "Saved credentials cannot be reused for a different service configuration. Create a separate connection.")
        return saved["value"]

    @router.post("/api/connections/{cid}/custom-secret")
    def save_custom(cid: str, request: Request, body: CustomSecretBody):
        who = b.identity(request, {"human"})
        row = b.connection(who, cid)
        if row["provider"] != "custom_secret":
            raise HTTPException(409, "Wrong connection type")
        spec = json.loads(row["setup_spec"] or "{}")
        if spec.get("oauth"):
            raise HTTPException(409, "Use the secure OAuth application form")
        if spec:
            require_confirmation(row, credential_hosts(spec), {body.confirmed_host})
        value = body.value
        if not value and row["status"] == "ready":
            value = saved_value(who, cid, row, spec, body)
        try:
            config, host = custom_config(value, spec, body)
        except secret_service.ServiceError as e:
            raise HTTPException(400, str(e)) from None
        with b.connection_lock(cid), b.lock:
            current = b.connection(who, cid)
            if current["setup_spec"] and (body.setup_request != current["setup_request"] or current["setup_spec"] != row["setup_spec"]):
                raise HTTPException(409, "Setup changed; review the updated form and save again")
            b.audit(who, cid, "credential.store", "requested")
            saved = b.put(cid, {"value": config}, owner=who["actor"])
            b.audit(who, cid, "credential.store", "stored", receipt_id=saved.receipt, version=saved.version)
            b.sql("UPDATE connections SET status=?,version=?,approved_host=? WHERE id=?",
                  ("ready", saved.version, host, cid))
        return {"connection_id": cid, "status": "ready"}

    @router.post("/api/connections/{cid}/oauth-application")
    def save_oauth_application(cid: str, request: Request, body: OAuthApplicationBody):
        who = b.identity(request, {"human"})
        with b.connection_lock(cid), b.lock:
            row = b.connection(who, cid)
            spec = json.loads(row["setup_spec"] or "{}")
            if row["provider"] != "custom_secret" or not spec.get("oauth"):
                raise HTTPException(409, "Prepare an OAuth connection first")
            if row["setup_request"] != body.setup_request:
                raise HTTPException(409, "Setup changed; review the updated form")
            try:
                spec = connection_setup.validate(spec)
            except (ValueError, secret_service.ServiceError):
                raise HTTPException(422, "Invalid OAuth definition") from None
            hosts = credential_hosts(spec)
            require_confirmation(row, hosts, {body.confirmed_host, *body.confirmed_hosts})
            b.audit(who, cid, "oauth.application", "requested")
            saved = b.put("oauth-app-" + cid, {"value": {"client_id": body.client_id, "client_secret": body.client_secret, "spec": spec}},
                          owner=who["actor"])
            b.audit(who, cid, "oauth.application", "stored", receipt_id=saved.receipt, version=saved.version)
            b.sql("UPDATE connections SET oauth_app_version=?,status='awaiting_user',approved_host=? WHERE id=?",
                  (saved.version, " ".join(hosts), cid))
            b.sql("DELETE FROM oauth_states WHERE connection=?", (cid,))
        return {"connection_id": cid, "status": "awaiting_user"}

    # Authorization starts only from the trusted human panel. The agent gets no URL carrying
    # state, code or token, and cannot complete or submit the human callback.
    @router.post("/api/connections/{cid}/authorize")
    def begin_authorize(cid: str, request: Request, body: Optional[AuthorizeBody] = None):
        who = b.identity(request, {"human"})
        row = b.connection(who, cid)
        grant = body.grant if body is not None else ""
        custom_oauth = row["provider"] == "custom_secret" and bool(json.loads(row["setup_spec"] or "{}").get("oauth"))
        if not custom_oauth and providers.CATALOG.get(row["provider"], {}).get("method") != "oauth":
            raise HTTPException(409, "This connection uses the secure input panel")
        if custom_oauth:
            cfg = b.oauth_application(row)

            def link(state, challenge):
                return service_oauth.authorize(cfg["spec"], cfg, b.redirect(), state, challenge)
        else:
            def link(state, challenge):
                return providers.authorize(row["provider"], b.google(), b.redirect(), state, challenge, grant)
        try:
            if grant and custom_oauth:
                raise HTTPException(409, "This permission does not apply to this connection")
            return consent.begin(b, who, cid, link, grant)
        except secret_service.ServiceError as e:
            raise ReasonedError(409, str(e), refusal_reason(str(e))) from None
        except providers.ProviderError as e:
            raise HTTPException(409, str(e)) from None

    @router.get(CALLBACK)
    def oauth_callback(request: Request, state: str = "", code: str = "", error: str = ""):
        who = b.identity(request, {"human"})

        def exchange(row, verifier, grant):
            if row["provider"] != "custom_secret":
                return providers.tokens(row["provider"], b.google(), code=code, verifier=verifier, redirect=b.redirect(), grant=grant)
            cfg = b.oauth_application(row)
            value = service_oauth.exchange(cfg["spec"], cfg, code=code, verifier=verifier, redirect=b.redirect())
            return {**value, "oauth_application": cfg}

        def describe(row, value):
            return providers.account_email(row["provider"], value), " ".join(providers.permissions(row["provider"], value.get("scope", "")))

        return consent.finish(b, who, state, code, error, exchange=exchange, describe=describe, refusals=(secret_service.ServiceError,),
                              route=CALLBACK)

    router.routes.extend(r for r in accounts.build(b).routes
                         if r.path in SHARED or (r.path == "/api/connections" and "GET" in r.methods))
    return router
