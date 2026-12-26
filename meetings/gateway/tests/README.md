# meetings/gateway/tests

Tests of the whole Gateway: `create_app` with stand-ins for Identity, the services behind it and the bus. What belongs to
one code folder is tested in that folder's own `tests/`.

| File | What it is |
|---|---|
| `conftest.py` | the stand-ins every test here and in the code folders uses: an authorizer, a recording downstream, an in-process bus |
| `rfc8032.py` | the published test key the signing vectors of `gateway-identity.v1` are made with |
| `test_proxy.py` | a call without a good key, the headers a caller may not send, the answer passed on as it came |
| `test_scope_matrix.py` | every declared route against every scope |
| `test_adapters_resolve.py` | asking Identity: what is retried, what is a 401 and what is a 503 |
| `test_bot_limits_header.py` | the caller's bot limit as the Meeting API receives it |
| `test_config_contract.py` | the settings check at start, and the signing key it refuses |
| `test_declared_values.py` | what a setting may hold: a wrong value stops the start, and an older word keeps its meaning |
| `test_identity_answers_contract.py` | what the Gateway does with Identity's answers, fed the `identity.v1` goldens |
| `test_main_settings.py` | `python -m vexa_gateway` names every wrong setting in one message |
| `conformance/` | the shipped Gateway against its sealed contracts, a package of its own |
| `meeting-status-ws/` | a meeting's status frame from the Meeting API reaches a socket unchanged, a package of its own |
| `webhook-signing/` | a user's webhook secret signs their delivery, through the real services, a package of its own |

Run from `meetings/gateway`: `uv run pytest -q`.
