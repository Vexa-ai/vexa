"""The service door: how a separate flows engine and the services of this deployment reach each other, on a
port of its own. There is no door without its key.
"""
from __future__ import annotations

from vexa_gateway.service_door.app import (FLOWS_INBOUND, FLOWS_OUTBOUND, build_door_app, create_door_app,
                                           door_port)

__all__ = ["FLOWS_INBOUND", "FLOWS_OUTBOUND", "build_door_app", "create_door_app", "door_port"]
