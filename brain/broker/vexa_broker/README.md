# credential_broker

| Module | Concern |
|---|---|
| `main.py` | composition root: preflight → settings → store → app (`uvicorn credential_broker.main:app`) |
| `app.py` | the app factory: the assertion middleware, the error handlers, the health probe; includes the routes |
| `broker.py` | the shared core every route calls: metadata access, the store port, caller checks, the audit trail, typed fault lines, OAuth helpers |
| `models.py` | the request bodies, one strict model per contract request shape |
| `metadata.py` | the state directory: `metadata.sqlite`'s schema and its additive migration, and the broker-private HMAC key |
| `broker-routes.v1.json`, `route_table.py` | the one route table: every mounted route classed (`send`, `credential-handout`, `other`) with its owner, a send or hand-out route with its ruling; the app refuses to start on any other route or an unowned one; `VEXA_CONNECTIONS_ROUTES` (required) names the deployment |
| `routes_connections.py` | the calendar connection's lifecycle: list, setup (Google Calendar only), consent and the Google callback, disconnect, delete |
| `routes_sensors.py`, `sensor_grants.py` | the sensors role's calendar-changes read, which reads only under a live grant the person issued on that connection; the person's grant routes (`/api/sensor-grants`: issue, list, revoke; agent and human roles); and the one-time upgrade adoption for calendars the audit shows a sensor was already reading |
| `assertion.py` | VENDORED from `core/agent/contracts/credential-broker.v1/assertion.py` — edit the canonical copy, then copy it here byte for byte |
| `identity_token.py` | VENDORED from `meetings/shared/contracts/gateway-identity.v1/identity_token.py` — verifies the gateway's signature an agent-role call carries; the broker holds the public key only |
| `store.py` | the store port: `LocalEncryptedStore` (AES-256-GCM, default) and `OpenBaoStore` (KV v2); `healthy()` is an authenticated check (`/ready`) |
| `settings.py` | environment → `Settings`; refuses an unusable configuration at boot |
| `providers.py` | Google OAuth for the read-only calendar connection, the Gmail message decoder and draft builder `brain_gmail.py` uses — fixed URLs and scopes |
| `provider_base.py` | what every adapter shares: `ProviderError`, the upstream-fault mapping, the bearer header, the single-address check, the Gmail scopes |
| `faults.py` | `UpstreamFault`: Google unreachable, rate-limiting or answering unusably — 503/502 and a typed `broker_fault` line, never a refusal the person is told to fix |
| `reasons.py` | the typed `reason` every refusal and fault carries (`store_unavailable`, `reconnect_required`, `provider_error`, `sensor_grant_required`; credential-broker.v1 `Error`), and `ReasonedError`, which `app.py` renders beside the sentence |
| `obs.py` | `logevent.v1` lines — names and kinds, never values |
| `config.v1.json`, `config_preflight.py` | the config contract; the preflight is VENDORED from `meetings/shared/contracts/config.v1/preflight.py` |

Deleted on R21 (delete, not switch off; every send or hand-out route nothing owns): the SMTP credential (`routes_mail.py`, `mail_secret.py`), custom-service setup and calls incl. Telegram (`secret_service.py`, `service_oauth.py`, `connection_setup.py`, `setup_schema.py`, `ssrf.py`), account reads, Gmail draft and draft-update, calendar events that mail guests (`calendar_changes.py`, `action_policy.py`), the preferences they read, and the Git, bot-account and model-key hand-outs (`routes_git.py`, `import_git_legacy.py`, `routes_bots.py`, `routes_signals.py`, `signals_key.py`). Git history keeps them.

May depend on: the standard library, fastapi, httpx, pydantic, cryptography. Nothing else in the
repository is imported.
