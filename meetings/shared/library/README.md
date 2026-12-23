# library

Code that two or more meetings services must run in exactly the same way, kept once.

| Folder | Why it exists | Contract | Used by |
|---|---|---|---|
| `vexa_shared/outbound_url` | may a service fetch an address a person gave it; the connection is pinned to the checked address | outbound-url.v1 | meeting-api, identity |
| `vexa_shared/logs` | one line per event, written the same way by every service, with nothing secret in it | logevent.v1 | gateway, identity, meeting-api, runtime |
| `vexa_shared/meeting_tables` | the three tables of a meeting, declared once for the services that read them | the database schema, held by `tests/meeting_tables.sql` | meeting-api, identity |
| `vexa_shared/settings_check` | a service's settings are checked before it starts, every mistake named at once, and shown in its health answer | config.v1 | gateway, identity, meeting-api, runtime; transcription and clients/mcp still keep their own check |

**What may live here:** code with a contract of its own, used by two services or more. It imports no service. What one service uses stays in that service.

**Who may import what:**

| Folder | May import |
|---|---|
| `logs` | nothing of ours: every other folder may log |
| `meeting_tables` | nothing of ours; it declares tables and holds no query |
| `outbound_url`, `settings_check` | `logs` |

Each folder is entered by its `__init__.py`. No folder here imports a service, and there is no circle.

**How a service gets it:** its image copies `meetings/shared/library/vexa_shared` beside the service's own
package, and its tests name `../shared/library` in `pythonpath`. The packages this code needs (`sqlalchemy`,
`httpx`) are then the service's own: `logs` and `settings_check` need the standard library alone. A program
outside this tree can install it as the package `vexa-shared`. Each service keeps its own declaration of settings, `config.v1.json`, and hands it
to the check.

**Run its tests:**

```
cd meetings/shared/library && uv run pytest
```
