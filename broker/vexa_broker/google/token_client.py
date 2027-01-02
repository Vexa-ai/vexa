"""The client by which the code of a Google sign-in is traded: one POST to Google's token address, and nothing else ever leaves by it."""
from __future__ import annotations

import httpx

from ..connections.grants import Refused

TOKEN_HOST = "oauth2.googleapis.com"
TOKEN_URL = "https://" + TOKEN_HOST + "/token"


class TokenGuardTransport(httpx.BaseTransport):
    """Each request is looked at as it would leave, on its final address, before the transport within sees it. A refusal sends nothing."""

    def __init__(self, inner: httpx.BaseTransport):
        self._inner = inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if request.method != "POST" or url.scheme != "https" or url.userinfo or url.port not in (None, 443) or url.host != TOKEN_HOST \
                or url.raw_path != b"/token":
            raise Refused("guard_refused")
        return self._inner.handle_request(request)

    def close(self) -> None:
        self._inner.close()


def token_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """No redirect is followed, and no proxy is taken from the environment."""
    return httpx.Client(transport=TokenGuardTransport(transport or httpx.HTTPTransport()), timeout=15, follow_redirects=False)
