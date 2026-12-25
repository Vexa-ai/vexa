"""A person's own LiveKit server (credential-broker.v1 `/api/internal/livekit-server`, role `bots`).

The key pair opens every room of that server, so it is written here and never read back. A listener needs one thing
of it, a token for one room, and `listen` signs that token here: join, hear, publish nothing, and be seen in the
list of participants.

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

from fastapi import APIRouter, Request

from .broker import Broker
from .models import LiveKitServerBody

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

    @router.post("/api/internal/livekit-server")
    def livekit_server(request: Request, body: LiveKitServerBody):
        """Save, read (without the secret) or delete a person's server, or sign a listener's token with its key."""
        who = b.identity(request, {"bots"})
        path = record_path(body.owner)
        action = "livekit.server." + body.action
        operation = uuid.uuid4().hex
        token = None
        with b.lock:
            b.audit(who, path, action, "requested", operation=operation)
            if body.action == "save":
                saved_at = datetime.fromtimestamp(time.time(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                b.remove(path)      # a replaced key is not kept as the version before
                b.put(path, {"url": body.url, "api_key": body.api_key, "api_secret": body.api_secret,
                             "saved_at": saved_at}, owner=body.owner)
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
