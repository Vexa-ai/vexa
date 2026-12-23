"""features.py — which unproven features this install serves (``VEXA_FEATURES``), as the edge sees them.

The edge answers one install-scope switch, at boot, before ``FastApiMCP`` derives the surface:
``browser_bots`` off ⇒ its three built-in tools (:data:`BOT_ACCOUNT_TOOLS`) are not registered, so
``tools/list`` does not name them (meeting-api refuses their routes anyway).

Every service reads ``VEXA_FEATURES`` with the same rules; a service may not import another, so each
carries its own copy of the parse, and its tests hold the cases:

    empty or unset  every feature off (the release default)
    ``all``         every feature on (a dev stack)
    ``a,b``         just the named ones on
    ``all,-a``      a ``-name`` after ``all`` takes one back
"""
from __future__ import annotations

import os
from typing import Mapping, Optional

ENV = "VEXA_FEATURES"
BROWSER_BOTS = "browser_bots"
#: The edge's own tools that belong to ``browser_bots`` (operation ids in builtin_tools.py).
BOT_ACCOUNT_TOOLS = frozenset({"browser_session_open", "bot_accounts_list", "bot_account_verify"})


def switched_on(name: str, env: Optional[Mapping[str, str]] = None) -> bool:
    """``name``'s answer from ``VEXA_FEATURES``, by the rules above."""
    raw = str((env if env is not None else os.environ).get(ENV) or "")
    on = False
    for token in (t.strip().lower() for t in raw.split(",")):
        if not token:
            continue
        value = not token.startswith("-")
        token = token.lstrip("-+").strip()
        if token in ("all", name):
            on = value
    return on
