"""LiveKit access tokens: HS256 JWTs signed with the server's API secret, each for one room.

`iss` is the API key, `sub` the participant identity, `video` the grant.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from typing import Any, Optional


#: LiveKit refuses an API secret shorter than 32 characters; so do we, at boot.
MIN_SECRET_LEN = 32
#: A participant's token: long enough to join and reconnect inside one call, no longer.
DEFAULT_PARTICIPANT_TTL_SEC = 600
#: An admin token exists for one room-service call.
ADMIN_TTL_SEC = 60
LISTENER_IDENTITY = "vexa-listener"

PARTICIPANT_GRANT = {"roomJoin": True, "canPublish": True, "canSubscribe": True, "canPublishData": True}
LISTENER_GRANT = {"roomJoin": True, "hidden": True, "canSubscribe": True,
                  "canPublish": False, "canPublishData": False}
ADMIN_GRANT = {"roomAdmin": True, "roomCreate": True, "roomList": True}


@dataclass(frozen=True)
class LiveKitConfig:
    """Where the server is and the key pair that signs for it.

    ``url`` is what a browser connects to (the public ``wss://`` address); ``internal_url`` is what
    meeting-api and the listener use inside the deployment (defaults to ``url``)."""

    url: str
    api_key: str
    api_secret: str
    internal_url_override: Optional[str] = None

    @property
    def internal_url(self) -> str:
        return self.internal_url_override or self.url

    @property
    def http_url(self) -> str:
        """The room service's HTTP base: the internal address with ``ws`` → ``http``."""
        u = self.internal_url.rstrip("/")
        if u.startswith("wss://"):
            return "https://" + u[len("wss://"):]
        if u.startswith("ws://"):
            return "http://" + u[len("ws://"):]
        return u

    def validate(self) -> "LiveKitConfig":
        if not self.url.startswith(("ws://", "wss://")):
            raise ValueError("LIVEKIT_URL must be a ws:// or wss:// address")
        if not self.api_key:
            raise ValueError("LIVEKIT_API_KEY is empty")
        if len(self.api_secret) < MIN_SECRET_LEN:
            raise ValueError(f"LIVEKIT_API_SECRET must be at least {MIN_SECRET_LEN} characters")
        return self

    @classmethod
    def from_env(cls) -> Optional["LiveKitConfig"]:
        """The deployment's LiveKit, or None when calls are not deployed (no LIVEKIT_URL). A URL
        with a missing or short key is a boot refusal, not a silent absence."""
        url = (os.getenv("LIVEKIT_URL") or "").strip()
        if not url:
            return None
        return cls(
            url=url,
            api_key=(os.getenv("LIVEKIT_API_KEY") or "").strip(),
            api_secret=(os.getenv("LIVEKIT_API_SECRET") or "").strip(),
            internal_url_override=(os.getenv("LIVEKIT_INTERNAL_URL") or "").strip() or None,
        ).validate()


def participant_token(cfg: LiveKitConfig, *, room: str, identity: str, name: Optional[str] = None,
                      ttl_sec: int = DEFAULT_PARTICIPANT_TTL_SEC, now: Optional[float] = None,
                      metadata: Optional[str] = None, attributes: Optional[dict] = None) -> str:
    """A person's token: join this one room, publish (audio, video), subscribe, send data. It does not let them
    change their own name, metadata or `attributes`."""
    video = {"room": room, **PARTICIPANT_GRANT}
    return _sign(_claims(cfg, identity=identity, video=video, ttl_sec=ttl_sec, now=now, name=name,
                         metadata=metadata, attributes=attributes), cfg.api_secret)


def listener_token(cfg: LiveKitConfig, *, room: str, ttl_sec: int, now: Optional[float] = None) -> str:
    """The transcription listener's token: hidden from the participant list, subscribe only."""
    video = {"room": room, **LISTENER_GRANT}
    return _sign(_claims(cfg, identity=f"{LISTENER_IDENTITY}-{room}", video=video, ttl_sec=ttl_sec,
                         now=now, name="Vexa transcription"), cfg.api_secret)


def admin_token(cfg: LiveKitConfig, *, room: str, now: Optional[float] = None) -> str:
    """A room-service token for one room: create it, read it, end it."""
    video = {"room": room, **ADMIN_GRANT}
    return _sign(_claims(cfg, identity="vexa-meeting-api", video=video, ttl_sec=ADMIN_TTL_SEC, now=now),
                 cfg.api_secret)


def _claims(cfg: LiveKitConfig, *, identity: str, video: dict, ttl_sec: int, now: Optional[float],
            name: Optional[str] = None, metadata: Optional[str] = None,
            attributes: Optional[dict] = None) -> dict:
    t = int(time.time() if now is None else now)
    claims: dict[str, Any] = {"iss": cfg.api_key, "sub": identity, "nbf": t, "exp": t + int(ttl_sec),
                              "video": video}
    if name:
        claims["name"] = name
    if metadata:
        claims["metadata"] = metadata
    if attributes:
        claims["attributes"] = attributes
    return claims


def _sign(claims: dict, secret: str) -> str:
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode())
    sig = hmac.new(secret.encode("utf-8"), f"{head}.{body}".encode("ascii"), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64(sig)}"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
