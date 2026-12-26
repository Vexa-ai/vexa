"""A person's own LiveKit server (credential-broker.v1 `/api/internal/livekit-server`, role `bots`).

Served beside the bot accounts, but switched off unless the deployment sets VEXA_CONNECTIONS_LIVEKIT_SERVERS=on: off,
only `delete` is taken, so a server kept while it was on can always be destroyed, and anything else is refused. The key pair opens every
room of that server, so it is written here and never read back. A listener needs one thing of it, a token for one room, and `listen` signs that token
here: join, hear, publish nothing, and be seen in the list of participants. The broker calls no LiveKit server itself.

One server per person: ``livekit/<user>`` holds ``{url, api_key, api_secret, saved_at}``, sealed with the owner.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request

from ..broker import Broker
from ..store.port import KEEP_VERSIONS
from .bodies import LiveKitServerBody
from .door import LIVEKIT, ROLE

LISTENER_IDENTITY = "vexa-transcription"
LISTENER_NAME = "Vexa transcription"


def record_path(owner: str) -> str:
    return "livekit/" + owner.removeprefix("user:")


def listener_token(server: dict, room: str, ttl_sec: int) -> str:
    """A LiveKit access token (HS256) for one room: subscribe only, not hidden. Each token has an identity of its
    own: the server puts out a participant when another joins with the same identity, and two listeners may be in
    one room (two accounts that saved the same server, or a start while the one before still leaves)."""
    now = int(time.time())
    claims = {
        "iss": server["api_key"], "sub": f"{LISTENER_IDENTITY}-{uuid.uuid4().hex[:12]}", "name": LISTENER_NAME, "nbf": now, "exp": now + ttl_sec,
        "video": {"room": room, "roomJoin": True, "canSubscribe": True, "canPublish": False, "canPublishData": False},
    }
    signed = ".".join(_b64(json.dumps(part, separators=(",", ":")).encode())
                      for part in ({"alg": "HS256", "typ": "JWT"}, claims))
    return signed + "." + _b64(hmac.new(server["api_secret"].encode(), signed.encode(), hashlib.sha256).digest())


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def build(b: Broker) -> APIRouter:
    router = APIRouter()

    @router.post(LIVEKIT)
    def livekit_server(request: Request, body: LiveKitServerBody):
        """Save, read (without the secret) or delete a person's server, or sign a listener's token with its key."""
        who = b.identity(request, {ROLE})
        if not b.settings.livekit_servers and body.action != "delete":
            raise HTTPException(403, "LiveKit servers are switched off in this deployment")
        path = record_path(body.owner)
        action = "livekit.server." + body.action
        operation = uuid.uuid4().hex
        token = None
        with b.lock:
            b.audit(who, path, action, "requested", operation=operation)
            if body.action == "save":
                saved_at = datetime.fromtimestamp(time.time(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                new = {"url": body.url, "api_key": body.api_key, "api_secret": body.api_secret, "saved_at": saved_at}
                # the new server is written before the old one goes: a store that fails here keeps the server it had
                b.put(path, new, owner=body.owner)
                # written again, so the store's own trim (KEEP_VERSIONS) destroys the replaced key rather than keeping it
                # as the version before; a store that fails now has saved the new server, and the old key goes at the next save
                try:
                    for _ in range(KEEP_VERSIONS - 1):
                        b.put(path, new, owner=body.owner)
                except HTTPException:
                    b.fault("livekit", "replaced_key_kept", route=LIVEKIT)
            elif body.action == "delete":
                b.remove(path)
            record = b.get(path, owner=body.owner)
            server = record.data if record else None
            if body.action == "listen" and server:
                token = listener_token(server, body.room, body.ttl_sec)
            b.audit(who, path, action, "success", operation=operation)
        shown = {key: server[key] for key in ("url", "api_key", "saved_at")} if server else None
        return {"server": shown, "token": token}

    return router
