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
| `conformance/` | the shipped Gateway against its sealed contracts, a package of its own |

Run from `meetings/gateway`: `uv run pytest -q`.
