# vexa_meeting_api

The service that owns a meeting: from the request for a bot until its transcript, recording and status have
reached the people allowed to see them. One process, one FastAPI app. What it answers and what it talks to is
in [the page above](../README.md).

| File | Why it exists |
|---|---|
| `__init__.py` | the door: `create_app` |
| `__main__.py` | `python -m vexa_meeting_api`: read the configuration, make the production app, serve it |
| `app.py` | `create_app`: mounts every part and hands each its collaborators; one left out is an in-memory stand-in |
| `health.py` | `GET /health`: the service, its background loops and what this deployment can do |
| `capability_rows.py` | the capability rows of `/health`, read without stopping the event loop |
| `release_version.py` | the release this process runs |
| `boot/` | production start-up: settings read once, real adapters behind every port, the background loops |
| `doors/` | the checks at the boundary: who may come in, and which text may go out |
| `bots/` | a meeting's bots: starting one, following it to an end, what it signs in as and runs |
| `meeting/` | the meeting itself: its row and tables, who may read it, the room of a call |
| `outputs/` | what a meeting leaves behind: transcript, chat, recordings, notes, files in and out |
| `platforms/` | the official doors of meeting platforms, each off until its settings are made |
| `schedule/` | bots that start by themselves: a person's calendar as planned meetings |
| `events/` | what others are told: webhooks, and facts for an events API |
| `machinery/` | tools that hold no meeting rule: database engine, logs, metrics, settings |
| `maintenance/` | operator commands run once by hand after an upgrade |

A folder is imported through its own door, `vexa_meeting_api.<group>.<folder>`. Each has a page of its own.
Contracts are read by path from `meetings/shared/contracts/`; no other service's code is imported.

## A session block awaits only the session

Inside `async with session_factory() as db:`, await only the session, or a helper you hand `db` to. Never
await Redis, HTTP, object storage or the runtime while a session is open: a connection left idle in a
transaction holds its place in the pool, and every other request waits for it. Do the database work first,
copy the rows you need to plain values, close the session, then do the rest.

`tests/test_source_transaction_scope.py` reads the source and fails on any other await inside a session
block, or in a function that was handed a live session. A real exception goes in its `ALLOWLIST` with one
line on why.
