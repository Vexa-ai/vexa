"""The Jitsi servers that may send sound here: who declared each, its host, and the hash of its secret.

``VEXA_JITSI_SERVERS`` is a JSON list. The secret itself is never in it, only its SHA-256, so reading the setting
gives nobody the right to send. Unset, every call to the door is refused.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional

ENV = "VEXA_JITSI_SERVERS"

_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
_HOST = re.compile(r"(?=.{1,253}\Z)[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_FIELDS = {"id", "owner_id", "host", "secret_sha256", "starts_by_itself"}
#: Compared against when the server is unknown, so an unknown id and a wrong secret take the same path.
_NOBODY = "0" * 64


@dataclass(frozen=True)
class JitsiServer:
    server_id: str
    owner_id: int
    host: str
    secret_sha256: str = field(repr=False)
    #: A room of this server that nobody asked for gets a meeting when its bridge connects.
    starts_by_itself: bool = False


class DeclaredServers:
    def __init__(self, servers: Iterable[JitsiServer] = ()) -> None:
        self._by_id = {server.server_id: server for server in servers}

    def __bool__(self) -> bool:
        return bool(self._by_id)

    def proven(self, server_id: str, secret: Optional[str]) -> Optional[JitsiServer]:
        """The declared server, when the caller holds its secret. None says no more than that."""
        server = self._by_id.get(server_id)
        given = hashlib.sha256((secret or "").encode("utf-8", "surrogatepass")).hexdigest()
        same = hmac.compare_digest(given, server.secret_sha256 if server else _NOBODY)
        return server if server is not None and secret and same else None

    def of_owner(self, owner_id: int, host: str) -> Optional[JitsiServer]:
        """The server this person declared under this host."""
        return next((s for s in self._by_id.values() if s.owner_id == owner_id and s.host == host), None)


def read_servers(raw: str) -> list[JitsiServer]:
    """The setting's servers. ValueError says which entry is wrong and never repeats a value."""
    if not raw.strip():
        return []
    try:
        entries = json.loads(raw)
    except ValueError:
        raise ValueError(f"{ENV} is not JSON") from None
    if not isinstance(entries, list):
        raise ValueError(f"{ENV} must be a list")
    servers = [_server(n, entry) for n, entry in enumerate(entries, 1)]
    if len({s.server_id for s in servers}) != len(servers):
        raise ValueError(f"{ENV} names one id twice")
    if len({(s.owner_id, s.host) for s in servers}) != len(servers):
        raise ValueError(f"{ENV} names one host twice for one owner")
    return servers


def servers_from_env(env: Mapping[str, str] = os.environ) -> DeclaredServers:
    return DeclaredServers(read_servers(env.get(ENV) or ""))


def _server(n: int, entry: object) -> JitsiServer:
    def wrong(what: str) -> ValueError:
        return ValueError(f"{ENV} entry {n}: {what}")

    if not isinstance(entry, dict) or set(entry) - _FIELDS:
        raise wrong(f"must be an object of {', '.join(sorted(_FIELDS))}")
    server_id, owner, host = entry.get("id"), entry.get("owner_id"), entry.get("host")
    secret, by_itself = entry.get("secret_sha256"), entry.get("starts_by_itself", False)
    if not isinstance(server_id, str) or not _ID.fullmatch(server_id):
        raise wrong("id must be lowercase letters, digits and dashes")
    if not isinstance(owner, int) or isinstance(owner, bool) or owner < 1:
        raise wrong("owner_id must be a user's number")
    if not isinstance(host, str) or not _HOST.fullmatch(host):
        raise wrong("host must be the lowercase host name of the meeting links")
    if not isinstance(secret, str) or not _SHA256.fullmatch(secret) or secret in (_NOBODY, _hash_of_nothing()):
        raise wrong("secret_sha256 must be the lowercase hex SHA-256 of the secret")
    if not isinstance(by_itself, bool):
        raise wrong("starts_by_itself must be true or false")
    return JitsiServer(server_id, owner, host, secret, by_itself)


def _hash_of_nothing() -> str:
    return hashlib.sha256(b"").hexdigest()
