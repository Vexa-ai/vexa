# admission

Admission decides who is calling and whether they may reach the row their request matched.

| File | Why it exists |
|---|---|
| `__init__.py` | the door: the names other folders use |
| `address_guard.py` | the per-address guard for HTTP and /ws: rate limits and bans by caller address, switched by environment |
| `agent_admission.py` | which people may reach the agent's routes on a deployment that limits them |
| `body_limit.py` | refuse an over-size request body with 413 before any route reads it |
| `delegation.py` | a worker's delegation token, and the MCP's signed re-entry |
| `identity_token.py` | the signed identity (`gateway-identity.v1`): a copy of the shared file, held equal by a check |
| `ratelimit.py` | the per-user token bucket: a valid key may not fire unlimited requests |
| `removed_forms.py` | request forms and settings the gateway does not take |
| `taint.py` | the privacy mark a worker's session carries after it read something private |
| `ws_auth.py` | where a websocket's key comes from: a header, a subprotocol entry for browsers, or the deprecated query parameter |

How one request is decided (its key, its row's scopes, the signature) is still in `../app.py`.
