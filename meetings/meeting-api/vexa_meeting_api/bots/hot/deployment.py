"""The deployment's one HotBots, made once at start-up. Off unless VEXA_BOT_HOT_SOURCE names a source."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.bots.hot.hot_bots import HotBots
from vexa_meeting_api.bots.hot.source import BuiltIn, load_source

_default: Optional[HotBots] = None


def at_boot() -> Optional[HotBots]:
    """Loads the deployment's source once, before the app answers health checks. Without a source hot
    bots are off: no rollout is read and a launch gets nothing from here. A source that is named but
    cannot be loaded raises HotSourceMisconfigured, so the service does not start."""
    global _default
    source = load_source()
    _default = None if isinstance(source, BuiltIn) else HotBots.from_env(source)
    return _default


def default_hot_bots() -> Optional[HotBots]:
    """The deployment's, as ``at_boot`` made it, or None when hot bots are off."""
    return _default
