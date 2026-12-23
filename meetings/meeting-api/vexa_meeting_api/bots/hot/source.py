"""Which hot source a deployment has. VEXA_BOT_HOT_SOURCE names it as ``module:factory``; unset, hot
bots are off and every bot runs its image."""
from __future__ import annotations

import importlib
import os
from typing import Optional

from vexa_meeting_api.bots.hot.errors import HotSourceMisconfigured, NoHotSource
from vexa_meeting_api.bots.hot.ports import HotSource

ENV_SOURCE = "VEXA_BOT_HOT_SOURCE"


def load_source() -> HotSource:
    """The deployment's source, loaded once before the app answers health checks. Unset: ``BuiltIn``.
    Raises when it is set but cannot be loaded: HotSourceMisconfigured when it is malformed or its
    factory makes something without read(key) and link(key), else whatever the import or the factory
    raised. A typo never turns hot bots off unnoticed."""
    spec = (os.getenv(ENV_SOURCE) or "").strip()
    if not spec:
        return BuiltIn()
    module, sep, name = spec.partition(":")
    if not (module and sep and name):
        raise HotSourceMisconfigured(f"{ENV_SOURCE} must be module:factory")
    source = getattr(importlib.import_module(module), name)()
    if not (callable(getattr(source, "read", None)) and callable(getattr(source, "link", None))):
        raise HotSourceMisconfigured(
            f"{ENV_SOURCE}: {spec} made a {type(source).__name__}, which has no read(key) and link(key)")
    return source


class BuiltIn:
    """No hot files: every launch runs the image's own code and values."""

    def read(self, key: str) -> Optional[bytes]:
        return None

    def link(self, key: str) -> str:
        raise NoHotSource("no hot source: there are no bundles")
