"""The way to the Brain: one question to its API, as the Broker itself. The token is read for each and never logged; no redirect is followed and no
proxy used. What an answer means is for whoever asks."""
from __future__ import annotations

import json
from typing import Optional

import httpx

from ..obs import log_event


class Failed(Exception):
    """broker.v1 `failed`: it might succeed later (network, timeout, 5xx, 429). Never kept."""

    def __init__(self, reason: str, retry_after: int = 60):
        super().__init__(reason)
        self.reason, self.retry_after = reason, retry_after


_TLS = httpx.create_ssl_context()          # once: to make it costs more than to ask


class Core:
    def __init__(self, base: str, token_file: str, transport: Optional[httpx.BaseTransport] = None):
        self.base, self.token_file, self._transport = base.rstrip("/"), token_file, transport

    def ask(self, method: str, path: str, **sent) -> httpx.Response:
        """what the Brain answered, whatever it is; Failed when there was no answer, or no token to ask with"""
        try:
            with open(self.token_file, encoding="ascii") as f:
                token = f.read().strip()
            with httpx.Client(transport=self._transport or httpx.HTTPTransport(verify=_TLS), timeout=10, follow_redirects=False, trust_env=False) as http:
                return http.request(method, self.base + path, headers={"Authorization": "Bearer " + token}, **sent)
        except httpx.HTTPError:              # no answer: said below
            pass
        except (OSError, UnicodeDecodeError) as e:
            log_event("core_token_unreadable", level="warning", fields={"kind": type(e).__name__})
        raise Failed("core_unavailable", 30)

    def object_at(self, path: str, params: dict, missing=None) -> Optional[dict]:
        """the object at this address; None where there is none: a 404, if `missing(answer)` says so or is not given. Failed for anything else"""
        r = self.ask("GET", path, params=params)
        if r.status_code == 404 and (missing is None or missing(r)):
            return None
        if r.status_code != 200:
            raise Failed("core_unavailable", 30)
        try:
            data = r.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise Failed("core_bad_answer", 30)
        return data


def body_of(node: dict) -> Optional[dict]:
    """what a Node says: an object, sent as it is or as its text; None for anything else"""
    try:
        body = json.loads(node["body"]) if isinstance(node.get("body"), str) else node.get("body")
    except ValueError:
        return None
    return body if isinstance(body, dict) else None
