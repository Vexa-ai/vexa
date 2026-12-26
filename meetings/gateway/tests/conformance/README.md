# meetings/gateway/tests/conformance

A test harness, not a service: it drives the shipped Gateway against the sealed contracts of
`meetings/shared/contracts/`, with stand-ins for everything behind it. It has no image, no `src` and
no package name of its own; its helper modules and its tests lie together in this folder.

It lies in the service's `tests/`, not in a code folder's, because it tests the Gateway whole and touches a second service:
`vexa_gateway.create_app` and `vexa_gateway.run_multiplex` in front and, behind them, meeting-api's
app over its in-memory stores.

| File | What it is |
|---|---|
| `gateway_app.py` | the shipped app over fakes: a stand-in identity, meeting-api and bus |
| `fake_meeting_api.py` | a stand-in meeting-api that answers by contract |
| `ws_harness.py` | drives `run_multiplex` over a fake socket and a fake bus, frame by frame |
| `contracts.py` | loads the sealed schemas from `meetings/shared/contracts/` and validates a body or frame by path |
| `obs.py`, `downstream_obs.py` | capture the log lines on both sides of a hop |
| `test_*.py` | `api.v1`, `ws.v1` and `logevent.v1` asserted against the shipped Gateway |

Run it from this folder: `uv run pytest -q`. It has its own `pyproject.toml` and lock.
