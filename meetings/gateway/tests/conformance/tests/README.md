# tests — conformance of the gateway's public edge

| Suite | What it holds |
|---|---|
| `test_api_surface.py` | `api.v1`: each core path answers 2xx with a body that conforms to its sealed schema; no key and an unknown key are 401, a missing scope is 403; the goldens conform |
| `test_contract_conformance.py` | the reverse direction: everything the sealed `api.v1` promises exists in the implementation |
| `test_delegated_meeting_reads.py` | a delegated worker reads only the meetings inside its ceiling |
| `test_gateway_seam.py` | regression guards for the gateway app's public edge |
| `test_health.py` | `/health` answers in the conforming shape |
| `test_tracing.py` | trace propagation and structured logs |
| `test_ws_bot_only_key.py` | a `bot`-only key streams its own meeting over `/ws` and nobody else's |
| `test_ws_protocol.py` | `ws.v1`: subscribe and its ack, forwarded frames, malformed input, a missing key |

The gateway runs in-process against port fakes; no network and no Docker. From the repository root:

```bash
cd meetings/gateway/tests/conformance && uv run pytest -q
```
