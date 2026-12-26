"""What this folder asks of the folders above it. `server/wiring.py` hands these in at start; nothing here imports them."""

from typing import Any

calls: Any = None   # connections/calls.py: CFG, call
grants: Any = None   # connections/grants.py: SIGNIN_BROKER_S, filer, first_grant, grant_sight, new_account, sign_in_next
hooks: Any = None   # connections/hooks.py: erase_connections, erase_hooks
auth_tokens: Any = None   # mcp/auth_tokens.py: CFG, revoked, test_token
