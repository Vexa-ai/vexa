# maintenance

Operator commands run once by hand, after an upgrade, to clean what an earlier release left stored.
Each is an entry point of its own; nothing in the service imports this folder.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `scrub_host_tokens.py` | remove stored Zoom host tokens from `meetings.data`, mask passcodes in a bot's diagnostics |
| `erased_feed_sweep.py` | erase the Redis transcript keys of meetings whose transcript was deleted |
| `ports.py` | what the sweep needs from Postgres and Redis |

## Tests

`tests/` runs both commands: a dry run writes nothing, a second run finds nothing, no other meeting is touched.
