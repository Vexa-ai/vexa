"""`OpenBaoStore`, the other place: the OpenBao/Vault KV v2 HTTP API, for operators who already run one.
Its path layout is the one the 0.13.2 development harness used, so a deployment that ran the harness
keeps its stored credentials when it moves to this service. Its address is https, or plain http to
this host's loopback only (`address_allowed`): the vault token rides on every call.
"""
from __future__ import annotations

import ipaddress
import re
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

import httpx

from ..obs import log_event
from .port import KEEP_VERSIONS, Record, StoreUnavailable, check_path


def address_allowed(address: str) -> bool:
    """Whether the vault token may be sent to ``address``: an ``https://`` endpoint, or plain
    ``http://`` only to this host's loopback (a sidecar or a port-forward), where the token crosses
    no network. No credentials, query or fragment in the address itself.

    The same rule, parsed the same way, as meeting-api's service-authority URL
    (`service_authority/adapters.py`), without its in-cluster allowance: every request here carries
    the vault token, and an in-cluster name is still another host."""
    try:
        parsed = urlsplit(address or "")
        host = parsed.hostname
        parsed.port  # noqa: B018 — raises ValueError on a malformed port
    except ValueError:
        return False
    if not host or parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:
        return False
    if parsed.scheme == "https":
        return True
    if parsed.scheme != "http":
        return False
    if host.lower() == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    return bool(ip.is_loopback or (mapped is not None and mapped.is_loopback))


class OpenBaoStore:
    name = "openbao"

    def __init__(self, address: str, token_file: Path, mount: str = "connections", *, transport=None) -> None:
        if not address_allowed(address) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", mount):
            raise StoreUnavailable("config")
        self._address = address.rstrip("/")
        self._token_file = Path(token_file)
        self._mount = mount
        self._transport = transport

    def _request(self, method: str, path: str, *, body=None, params=None, allow_missing=False, kind="data"):
        try:
            token = self._token_file.read_text().strip()
        except OSError:
            raise StoreUnavailable("config") from None
        try:
            with httpx.Client(timeout=5, follow_redirects=False, transport=self._transport) as client:
                response = client.request(
                    method, f"{self._address}/v1/{self._mount}/{kind}/{path}",
                    headers={"X-Vault-Token": token}, json=body, params=params,
                )
        except httpx.HTTPError:
            raise StoreUnavailable("transport") from None
        if allow_missing and response.status_code == 404:
            return None
        if response.status_code == 400 and body and "options" in body:
            raise StoreUnavailable("conflict")
        if response.status_code in (401, 403):
            raise StoreUnavailable("config")
        if response.status_code >= 400:
            raise StoreUnavailable("transport")
        try:
            return response.json() if response.content else {}
        except ValueError:
            raise StoreUnavailable("transport") from None

    def put(self, path: str, data: dict, *, cas: Optional[int] = None) -> Record:
        check_path(path)
        body: dict = {"data": data}
        if cas is not None:
            body["options"] = {"cas": cas}
        result = self._request("POST", path, body=body)
        try:
            record = Record(data=data, version=int(result["data"]["version"]), receipt=str(result.get("request_id", "")))
        except (KeyError, TypeError, ValueError):
            raise StoreUnavailable("transport") from None
        # Retention: KV v2 destroys versions beyond the key's max_versions. Set after the write
        # landed, so a refusal here never loses a credential the provider has already rotated; a
        # refusal is logged, and the mount's own max_versions applies.
        try:
            self._request("POST", path, body={"max_versions": KEEP_VERSIONS}, kind="metadata")
        except StoreUnavailable as exc:
            log_event("broker_fault", level="warning", fields={"source": "store", "kind": "retention_" + exc.kind})
        return record

    def get(self, path: str, *, version: Optional[int] = None) -> Optional[Record]:
        check_path(path)
        params = {"version": str(int(version))} if version is not None else None
        result = self._request("GET", path, params=params, allow_missing=True)
        if result is None:
            return None
        try:
            payload = result["data"]
            if payload.get("data") is None:
                return None
            return Record(data=payload["data"], version=int(payload["metadata"]["version"]),
                          receipt=str(result.get("request_id", "")))
        except (KeyError, TypeError, ValueError):
            raise StoreUnavailable("transport") from None

    def delete(self, path: str) -> None:
        """Destroy every version of ``path`` and its metadata (KV v2 ``DELETE metadata/<path>``)."""
        check_path(path)
        self._request("DELETE", path, allow_missing=True, kind="metadata")

    #: A path nothing is ever written to. Reading it proves the token is alive and its policy still
    #: covers ``<mount>/data/*``: a 404 is healthy, 401/403 is a dead or narrowed token.
    PROBE_PATH = "vexa-readiness-probe"

    def healthy(self) -> bool:
        """An AUTHENTICATED check: the store answers this broker's token. ``/v1/sys/health`` alone
        stays 200 for an expired or revoked token while every credential operation fails, so the
        probe reads :data:`PROBE_PATH` with the token, the same call a credential read makes.
        Raises ``StoreUnavailable`` (``config`` for a refused or unreadable token, ``transport``
        for no answer)."""
        self._request("GET", self.PROBE_PATH, allow_missing=True)
        return True
