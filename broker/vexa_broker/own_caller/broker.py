"""The broker of a deployment with a caller of its own: the shared core (`../broker.py`) with every service role's key in one list,
Google grants made by this folder's adapter, and the applications of custom services.
"""
from __future__ import annotations

import json
from urllib.parse import urlsplit

from fastapi import HTTPException

from ..broker import Broker as Core
from ..door import assertion
from . import providers


def host_of(url: str) -> str:
    try:
        return (urlsplit(url or "").hostname or "").lower()
    except ValueError:
        return ""


def destination_host(spec: dict) -> str:
    """The host a human's secret is sent to for a prepared setup: the token endpoint for OAuth
    (it receives the client secret), otherwise the service endpoint (it receives the key)."""
    return host_of((spec.get("oauth") or {}).get("token_url", "") if spec.get("oauth") else spec.get("endpoint", ""))


def credential_hosts(spec: dict) -> list[str]:
    """Every host a prepared setup sends a credential to, each of which a human confirms.

    For OAuth that is the token endpoint (the client secret and the authorization code) and the
    service endpoint (the person's access token, on every call); otherwise the service endpoint
    alone. In order, without repeats."""
    hosts = [destination_host(spec)]
    if spec.get("oauth"):
        hosts.append(host_of(spec.get("endpoint", "")))
    return [h for i, h in enumerate(hosts) if h and h not in hosts[:i]]


def _label(text) -> str:
    return " ".join((text or "").split()).casefold()


def _host(row: dict) -> str:
    try:
        spec = json.loads(row.get("setup_spec") or "{}")
    except ValueError:
        spec = {}
    return (destination_host(spec) if spec else "") or (row.get("approved_host") or "").split(" ")[0]


class Broker(Core):
    def key_files(self) -> dict:
        """Every role's key file. A role without one signs nothing this broker accepts."""
        return {**self.settings.key_files, "bots": self.settings.bots_key_file, "git": self.settings.git_key_file}

    def key_for(self, role: str) -> bytes:
        return assertion.load_key(self.key_files().get(role, ""))

    def successor(self, row: dict) -> str:
        """The live connection the person created in place of deleted ``row``: same person, same
        kind, created after it, with the same name or (a custom service) the same destination host.
        The ready one first, then the newest. ``""`` when there is none."""
        candidates = self.sql("SELECT * FROM connections WHERE actor=? AND provider=? AND status!='deleted'"
                              " AND created>=? AND id!=? ORDER BY (status='ready') DESC, created DESC",
                              (row["actor"], row["provider"], row["created"] or 0, row["id"]), rows=True)
        mine = _host(row) if row["provider"] == "custom_secret" else ""
        for c in candidates:
            if _label(c["label"]) == _label(row["label"]) or (mine and _host(c) == mine):
                return c["id"]
        return ""

    def oauth_application(self, row: dict) -> dict:
        if not row["oauth_app_version"]:
            raise HTTPException(409, "Save the OAuth application first")
        return self.must_get("oauth-app-" + row["id"], row["oauth_app_version"], owner=row["actor"])["value"]

    def renewed(self, row: dict, value: dict) -> dict:
        return providers.refresh(row["provider"], self.google(), value)
