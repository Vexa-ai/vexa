# core/tests/mcp · the dynamic tool list (phase 1)

Tests for the tools a session is offered by the node it has open (`on`, `when`, `needs_change`, `opens`):
`core/api/tools/session.py`, its use in `core/api/mcp/endpoint.py`, and the session table in `core/sql/work/agent-sessions.sql`.

They live here, not in `core/api/`. What that changes: they are outside the words gate's scope (`core/api`, tests
included), so product words in them are not counted. Not `core/api/tests/` either: `shared/checks/gates/codegate` refuses any
Python file in a subdirectory of `core/api`, a `*_test.py` included (its subdirectory glob has no test exception).

| File | Needs | Run |
|---|---|---|
| `toolsession_test.py` | nothing (no database, no server) | `python3 core/tests/mcp/toolsession_test.py` (also in `shared/checks/check`) |
| `tool_door_test.py` | nothing (no database, no server) | `python3 core/tests/mcp/tool_door_test.py` (also in `shared/checks/check`): POST /v1/tool, offline |
| `mcp_open_test.py` | a seeded stand | see below |
| `../work/agent_session.py` | the stand's Postgres | like the other tests in `core/tests/work` |

`mcp_open_test.py`, on a stand made by `core/api/stand-up.sh seed`:

```
BRAIN_API=http://127.0.0.1:18640 BRAIN_SIGNER_KEY=results/api-keys/signer.key BRAIN_SEED=results/seed.json \
  [BRAIN_RESTART_CMD="<restarts brain-api on BRAIN_API>"] [BRAIN_API_REPLICA=http://127.0.0.1:18650] \
  .venv/bin/python core/tests/mcp/mcp_open_test.py
```

Block 8 (a restart or a second replica keeps the open node) runs only with `BRAIN_RESTART_CMD` or `BRAIN_API_REPLICA`.
Each run writes the fixture `shared/stand/fixtures/dev-stand/tools-open.json` as the operator and shows it only to that run's fresh people.
