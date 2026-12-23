# tables

The tables a meeting lives in (`meetings`, `transcriptions`, `meeting_sessions`) as the service's one
SQLAlchemy mirror, and the sets of statuses that the tables, their indexes and every reader agree on.
It imports no other folder of the service.

| File | Why it exists |
|---|---|
| `__init__.py` | the door |
| `models.py` | `Base`, `Meeting`, `Transcription`, `MeetingSession`: the only mirror, so there is one `declarative_base()` |
| `statuses.py` | the status sets, and the SQL text the list query and its indexes must share |
| `stale_requested.py` | which `requested` rows have no bot, and the rule that keeps their age honest |

## Tests

`tests/` proves that a write does not make an unstarted request look younger, and that the status sets agree
with the indexes.
