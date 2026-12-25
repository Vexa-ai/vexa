"""How an admitted request or socket reaches the service behind the gateway."""
from __future__ import annotations

from vexa_gateway.forward.http import Forwarder
from vexa_gateway.forward.jitsi_relay import run_jitsi_relay
from vexa_gateway.forward.multiplex import run_multiplex
from vexa_gateway.forward.vnc_relay import run_vnc_relay
from vexa_gateway.forward.voice_relay import run_voice_note_relay

__all__ = ["Forwarder", "run_jitsi_relay", "run_multiplex", "run_vnc_relay", "run_voice_note_relay"]
