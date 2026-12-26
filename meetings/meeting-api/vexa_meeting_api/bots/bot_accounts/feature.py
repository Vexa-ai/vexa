"""feature.py — whether this install serves browser sessions and bot accounts (``VEXA_FEATURES``).

Bot accounts are built but not yet proven, so a release install leaves the feature ``browser_bots``
OFF: every public ``/bot-accounts…`` route then answers 403 with one typed body, ``feature_disabled``
(a socket is closed 4403 before it is accepted). The ``/internal/…`` routes a workload or a bot calls
are not the feature's door and stay served, so a profile already saved stays readable. Saved accounts
stay in the broker and are listed again when the feature is switched on.

The switch itself is ``machinery/infra/features.py``. ``browser_bots`` is install-scope: no
company-layer policy switches it.
"""
from __future__ import annotations

import json
import re
from typing import Mapping, Optional

from vexa_meeting_api.machinery.infra.features import REASON, refusal, switched_on

FEATURE = "browser_bots"
SUMMARY = "browser sessions and bot accounts (sign a bot in once, bots join signed in)"
#: the public routes (router.py); ``/internal/bot-accounts/…`` does not match.
PUBLIC_ROUTES = re.compile(r"^/bot-accounts(/.*)?$")


def browser_bots_on() -> bool:
    """Whether this install serves bot accounts now."""
    return switched_on(FEATURE)


class BrowserBotsGate:
    """ASGI middleware: a public bot-account request while ``browser_bots`` is off is refused before
    any route, identity check or relay runs."""

    def __init__(self, app, env: Optional[Mapping[str, str]] = None):
        self.app = app
        self.env = env

    async def __call__(self, scope, receive, send):
        kind = scope.get("type")
        if kind in ("http", "websocket") and PUBLIC_ROUTES.match(scope.get("path", "")) \
                and not switched_on(FEATURE, self.env):
            if kind == "websocket":
                await send({"type": "websocket.close", "code": 4403, "reason": REASON})
                return
            body = json.dumps({"detail": refusal(FEATURE, SUMMARY)}).encode()
            await send({"type": "http.response.start", "status": 403,
                        "headers": [(b"content-type", b"application/json"),
                                    (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)
