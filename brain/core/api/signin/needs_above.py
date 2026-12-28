"""What this folder asks of the folders above it. `server/wiring.py` hands these in at start; nothing here imports them."""

from typing import Any

calls: Any = None   # connections/calls.py: CFG, call
grants: Any = None   # connections/grants.py: SIGNIN_BROKER_S, expiry, first_grant, sign_in_next, write_grant
declared_accounts: Any = None   # connections/declared_accounts.py: entries, filer
hooks: Any = None   # connections/hooks.py: erase_connections, erase_hooks
auth_tokens: Any = None   # oauth/tokens.py: CFG, revoked, test_token
