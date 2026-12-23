"""vexa-slim — a minimal, gateway-only client for the meetings control plane.

Public surface (highest → lowest):
    from vexa_slim import connect, listen_to_meeting    # cookbook: intent
    from vexa_slim import Slim                          # SDK: mechanism

Everything speaks api.v1 through the gateway only — no redis, no internals.
"""
from .client import Slim
from .cookbook import bot_on_meeting, connect, listen_to_meeting, read_transcript, whoami

__all__ = ["Slim", "connect", "whoami", "bot_on_meeting", "read_transcript", "listen_to_meeting"]
