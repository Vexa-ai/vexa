# tables

The tables a meeting lives in (`meetings`, `transcriptions`, `meeting_sessions`) as the service's one
SQLAlchemy mirror, and the sets of statuses every reader agrees on.
It imports no other folder of the service.

| File | Why it exists |
|---|---|
| `__init__.py` | exports nothing: each name is imported from its file, and `statuses` needs no SQLAlchemy |
| `models.py` | `Base`, `Meeting`, `Transcription`, `MeetingSession`: the only mirror, so there is one `declarative_base()`; and the rule that keeps the age of an unstarted request honest |
| `statuses.py` | the status sets (a bot runs, waits for a person, has not reached the meeting yet), and how old a `requested` row with no bot may grow |
| `stale_requested.py` | which `requested` rows have no bot, as a SQL condition |

## Tests

`tests/` proves that a write does not make an unstarted request look younger.
