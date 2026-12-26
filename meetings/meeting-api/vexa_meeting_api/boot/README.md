# boot

Production start-up: read the deployment once, put a real adapter behind every port, and run the
background loops beside the HTTP app. It is the only place that knows real adapters; only `__main__` and
the operator commands import it.

| File | Why it exists |
|---|---|
| `__init__.py` | names the package; import from the file that holds the part |
| `settings.py` | every environment reading, once, each refusing the boot when it cannot be used |
| `wiring.py` | `build_production_app`: the real adapter for each port of `create_app` |
| `official_sources.py` | which official ways into a meeting this deployment offers, by its settings |
| `parts.py` | `BootParts`: the real objects the app and the loops share, and `Pass`, one pass of a loop |
| `status_frames.py` | the `meeting.status` frame a person's open pages follow, for auto-join and the calendar sync |
| `background.py` | `LOOPS`, the table of loops, and the one way a pass is repeated, guarded and stopped |
| `loops_bots.py` | passes that keep bots honest: reconcile, service authority, auto-join, respawn, warm, queue, Redis users, browser sessions |
| `loops_transcript.py` | passes that move words: segment consumer, db writer, full-text index, a deadline for unfinished uploads |
| `loops_outbound.py` | passes that deliver: webhook retries, calendar sync, signal-tape janitor |

Loop names (`segment-consumer`, `db-writer`, `stop-reconcile`, ...) are the task names, the
single-flight lock keys and the `/health` heartbeat keys.
