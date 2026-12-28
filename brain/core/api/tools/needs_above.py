"""What this folder asks of the folders above it. `server/wiring.py` hands these in at start; nothing here imports them."""

from typing import Any

live_sessions: Any = None   # mcp/live_sessions.py: session_changed
routes: Any = None   # server/routes.py: V1
